"""Spec 087, requisitos 4 y 5: los estados de un ticket y quién los mueve."""

from __future__ import annotations

import pytest

from nexus_api.services.support_tickets.states import (
    InvalidTransition,
    TicketIsFinal,
    allowed_statuses,
    clears_response_clock,
    is_final,
    is_open_for_partner,
    partner_status,
    partner_transition,
    status_after_partner_reply,
    system_transition,
    team_transition,
)


def test_each_kind_has_its_machine() -> None:
    assert allowed_statuses("bug") == (
        "new",
        "in_progress",
        "blocked",
        "waiting_on_partner",
        "resolved",
        "closed",
    )
    assert allowed_statuses("question") == allowed_statuses("bug") == allowed_statuses("task")
    assert set(allowed_statuses("idea")) == {
        "new",
        "under_review",
        "planned",
        "shipped",
        "declined",
        "closed",
    }


def test_the_partner_never_sees_blocked() -> None:
    assert partner_status("bug", "blocked") == "in_progress"
    assert partner_status("bug", "waiting_on_partner") == "waiting_on_partner"
    assert partner_status("idea", "planned") == "planned"


def test_finals() -> None:
    assert all(is_final(s) for s in ("closed", "shipped", "declined"))
    assert not any(is_final(s) for s in ("resolved", "new", "planned", "waiting_on_partner"))
    assert is_open_for_partner("waiting_on_partner")
    assert not is_open_for_partner("resolved")
    assert not is_open_for_partner("shipped")


@pytest.mark.parametrize(
    ("status", "after"),
    [
        ("new", "new"),
        ("in_progress", "in_progress"),
        ("blocked", "blocked"),
        ("waiting_on_partner", "in_progress"),
        ("resolved", "in_progress"),
    ],
)
def test_a_partner_reply_reopens_what_waited_on_them(status: str, after: str) -> None:
    assert status_after_partner_reply("bug", status) == after


@pytest.mark.parametrize("status", ["closed", "shipped", "declined"])
def test_a_partner_cannot_reply_in_a_final(status: str) -> None:
    kind = "bug" if status == "closed" else "idea"
    with pytest.raises(TicketIsFinal):
        status_after_partner_reply(kind, status)


def test_partner_transitions() -> None:
    for status in ("new", "in_progress", "blocked", "waiting_on_partner"):
        assert partner_transition("bug", status, "resolve") == "resolved"
    assert partner_transition("question", "resolved", "close") == "closed"
    assert partner_transition("question", "resolved", "reopen") == "in_progress"
    with pytest.raises(InvalidTransition):
        partner_transition("bug", "new", "close")
    with pytest.raises(InvalidTransition):
        partner_transition("bug", "resolved", "resolve")
    with pytest.raises(InvalidTransition):
        partner_transition("bug", "closed", "reopen")
    with pytest.raises(InvalidTransition):
        partner_transition("idea", "under_review", "resolve")
    with pytest.raises(InvalidTransition):
        partner_transition("bug", "new", "delete")


def test_team_transitions() -> None:
    assert team_transition("bug", "new", "blocked") == "blocked"
    assert team_transition("idea", "under_review", "shipped") == "shipped"
    with pytest.raises(InvalidTransition):
        team_transition("bug", "closed", "in_progress")  # nunca desde un final
    with pytest.raises(InvalidTransition):
        team_transition("idea", "planned", "in_progress")  # no es de ideas
    with pytest.raises(InvalidTransition):
        team_transition("bug", "new", "planned")  # no es de fallos
    with pytest.raises(InvalidTransition):
        team_transition("idea", "planned", "closed")  # «Cerrada» es solo de F4
    with pytest.raises(InvalidTransition):
        team_transition("bug", "new", "new")


def test_system_transitions() -> None:
    assert system_transition("bug", "waiting_on_partner", "auto_resolve") == "resolved"
    assert system_transition("bug", "resolved", "auto_close") == "closed"
    with pytest.raises(InvalidTransition):
        system_transition("idea", "planned", "auto_close")
    with pytest.raises(InvalidTransition):
        system_transition("bug", "in_progress", "auto_resolve")


def test_what_stops_the_clock() -> None:
    for status in ("waiting_on_partner", "resolved", "closed", "shipped", "declined"):
        assert clears_response_clock(status)
    for status in ("new", "in_progress", "blocked", "under_review", "planned"):
        assert not clears_response_clock(status)
