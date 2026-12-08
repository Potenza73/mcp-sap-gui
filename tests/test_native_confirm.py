"""--native-confirm: the server asks in a Windows dialog when the client
cannot show its question (the Claude desktop app).

The dialog itself is replaced by a stub; the rules around it are the real
ones: default No, a yes faster than a person can answer is refused, only the
save point and only a plain yes/no question, every other case fails closed.
"""

import asyncio
import time
from typing import Any

import pytest

from mcp_sap_gui import confirmation, server
from mcp_sap_gui.confirmation import (
    APPROVED_BY_NATIVE,
    APPROVERS,
    CANNOT_ASK,
    confirmed_key,
)


class NoElicitCtx:
    """A client without elicitation: the request is refused at once."""

    async def elicit(self, message: str, response_type: Any = None, **_: Any):
        raise confirmation.McpError(code=-32601, message="Method not found")


@pytest.fixture
def native_on(monkeypatch):
    monkeypatch.setattr(confirmation, "_NATIVE_POINTS", frozenset({"save"}))
    monkeypatch.setattr(confirmation.sys, "platform", "win32")


def _stub(monkeypatch, answer: bool, delay: float = 0.0, seen: list | None = None):
    def fake(message: str) -> bool:
        if seen is not None:
            seen.append(message)
        time.sleep(delay)
        return answer

    monkeypatch.setattr(confirmation, "_show_native_dialog", fake)


def test_off_by_default_a_save_is_refused_as_before():
    with pytest.raises(ValueError, match="the user could not be asked"):
        asyncio.run(server._confirm_save(NoElicitCtx(), "F11"))


def test_yes_in_the_dialog_approves_as_native(native_on, monkeypatch):
    monkeypatch.setattr(confirmation, "NO_DIALOG_MS", 30.0)
    seen: list = []
    _stub(monkeypatch, True, delay=0.06, seen=seen)

    approved = asyncio.run(server._confirm_save(NoElicitCtx(), "F11"))

    assert approved == APPROVED_BY_NATIVE
    assert "You are about to F11 in SAP" in seen[0]


def test_no_in_the_dialog_cancels_the_save(native_on, monkeypatch):
    monkeypatch.setattr(confirmation, "NO_DIALOG_MS", 30.0)
    _stub(monkeypatch, False, delay=0.06)

    result = asyncio.run(server._confirm_save(NoElicitCtx(), "F11"))

    assert result["status"] == "cancelled"
    assert result["error"].startswith("Save declined by user (decline). Nothing was sent.")


def test_a_yes_faster_than_a_person_is_refused(native_on, monkeypatch):
    monkeypatch.setattr(confirmation, "NO_DIALOG_MS", 250.0)
    _stub(monkeypatch, True, delay=0.0)

    result = asyncio.run(server._confirm_save(NoElicitCtx(), "F11"))

    assert result["status"] == "cancelled"
    assert "without showing a dialog" in result["error"]


def test_a_dialog_that_cannot_open_fails_closed(native_on, monkeypatch):
    def broken(message: str) -> bool:
        raise OSError("no window station")

    monkeypatch.setattr(confirmation, "_show_native_dialog", broken)

    with pytest.raises(ValueError, match="the user could not be asked"):
        asyncio.run(server._confirm_save(NoElicitCtx(), "F11"))


def test_only_the_save_point_and_only_a_plain_yes_no(native_on, monkeypatch):
    _stub(monkeypatch, True, delay=0.3)

    # another point: not asked natively
    other = asyncio.run(confirmation.ask_user(
        NoElicitCtx(), points="field_writes", tool="sap_set_field", message="m"))
    assert other.action == CANNOT_ASK

    # a question with options: not asked natively
    options = asyncio.run(confirmation.ask_user(
        NoElicitCtx(), points="save", tool="sap_connect_existing", message="m",
        response_type=["a", "b"]))
    assert options.action == CANNOT_ASK


def test_not_on_other_platforms(native_on, monkeypatch):
    monkeypatch.setattr(confirmation.sys, "platform", "linux")
    assert not confirmation.native_dialog_applies(["save"], bool)


def test_the_approver_is_known_and_has_its_own_result_key():
    assert APPROVED_BY_NATIVE in APPROVERS
    assert confirmed_key(APPROVED_BY_NATIVE) == "confirmed_by_native_dialog"
    assert confirmed_key("user") == "confirmed_by_user"


def test_unknown_point_is_refused_in_the_config():
    with pytest.raises(ValueError, match="--native-confirm: unknown point"):
        server.ServerConfig(native_confirm=["transactions"])
