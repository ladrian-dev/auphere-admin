"""The states of a support ticket and who may move them (spec 087, research R5).

Bugs, questions and tasks: new → in_progress / blocked / waiting_on_partner →
resolved → closed. Ideas: new → under_review → planned → shipped or declined.
``closed`` is also valid for an idea, but only for the rows F4 closed without a
verdict: nobody can set it on an idea now.

The partner never sees ``blocked`` (it reads as «En curso»): it asks nothing
of them. Pure functions; the service applies them.
"""

from __future__ import annotations

from typing import Final

from nexus_api.db.models.support_ticket import (
    FINAL_STATUSES,
    IDEA_STATUSES,
    KIND_IDEA,
    STATUS_BLOCKED,
    STATUS_CLOSED,
    STATUS_IN_PROGRESS,
    STATUS_NEW,
    STATUS_RESOLVED,
    STATUS_WAITING,
    TICKET_STATUSES,
)

#: Partner actions on its own ticket (``POST …/transitions``).
ACTION_RESOLVE: Final = "resolve"
ACTION_CLOSE: Final = "close"
ACTION_REOPEN: Final = "reopen"
PARTNER_ACTIONS: Final = (ACTION_RESOLVE, ACTION_CLOSE, ACTION_REOPEN)

#: What the lifecycle job does.
SYSTEM_AUTO_RESOLVE: Final = "auto_resolve"
SYSTEM_AUTO_CLOSE: Final = "auto_close"

_OPEN_FOR_PARTNER: Final = frozenset(
    {STATUS_NEW, STATUS_IN_PROGRESS, STATUS_BLOCKED, STATUS_WAITING}
)
_CLEARS_CLOCK: Final = frozenset({STATUS_WAITING, STATUS_RESOLVED}) | FINAL_STATUSES


class InvalidTransition(ValueError):
    """The move is not allowed for this kind, status or actor."""


class TicketIsFinal(InvalidTransition):
    """Nothing more happens in a final ticket: open a new, linked one."""


def allowed_statuses(kind: str) -> tuple[str, ...]:
    return IDEA_STATUSES if kind == KIND_IDEA else TICKET_STATUSES


def is_final(status: str) -> bool:
    return status in FINAL_STATUSES


def is_open_for_partner(status: str) -> bool:
    """Shown under «Abiertos» in Soporte (anything not resolved or final)."""
    return status in _OPEN_FOR_PARTNER or status in ("under_review", "planned")


def partner_status(kind: str, status: str) -> str:
    """The status as the partner sees it: ``blocked`` reads as in progress."""
    del kind
    return STATUS_IN_PROGRESS if status == STATUS_BLOCKED else status


def clears_response_clock(status: str) -> bool:
    """The ball is not in Auphere's court any more (R6)."""
    return status in _CLEARS_CLOCK


def status_after_partner_reply(kind: str, status: str) -> str:
    if is_final(status):
        raise TicketIsFinal(status)
    if kind != KIND_IDEA and status in (STATUS_WAITING, STATUS_RESOLVED):
        return STATUS_IN_PROGRESS
    return status


def partner_transition(kind: str, status: str, action: str) -> str:
    if kind == KIND_IDEA or action not in PARTNER_ACTIONS:
        raise InvalidTransition(f"{kind}:{status}:{action}")
    if action == ACTION_RESOLVE and status in _OPEN_FOR_PARTNER:
        return STATUS_RESOLVED
    if action == ACTION_CLOSE and status == STATUS_RESOLVED:
        return STATUS_CLOSED
    if action == ACTION_REOPEN and status == STATUS_RESOLVED:
        return STATUS_IN_PROGRESS
    raise InvalidTransition(f"{kind}:{status}:{action}")


def team_transition(kind: str, status: str, to: str) -> str:
    if is_final(status) or to == status or to not in allowed_statuses(kind):
        raise InvalidTransition(f"{kind}:{status}->{to}")
    if kind == KIND_IDEA and to == STATUS_CLOSED:
        raise InvalidTransition("closed is only for ideas F4 closed without a verdict")
    return to


def system_transition(kind: str, status: str, action: str) -> str:
    if kind != KIND_IDEA:
        if action == SYSTEM_AUTO_RESOLVE and status == STATUS_WAITING:
            return STATUS_RESOLVED
        if action == SYSTEM_AUTO_CLOSE and status == STATUS_RESOLVED:
            return STATUS_CLOSED
    raise InvalidTransition(f"{kind}:{status}:{action}")


__all__ = [
    "ACTION_CLOSE",
    "ACTION_REOPEN",
    "ACTION_RESOLVE",
    "PARTNER_ACTIONS",
    "SYSTEM_AUTO_CLOSE",
    "SYSTEM_AUTO_RESOLVE",
    "InvalidTransition",
    "TicketIsFinal",
    "allowed_statuses",
    "clears_response_clock",
    "is_final",
    "is_open_for_partner",
    "partner_status",
    "partner_transition",
    "status_after_partner_reply",
    "system_transition",
    "team_transition",
]
