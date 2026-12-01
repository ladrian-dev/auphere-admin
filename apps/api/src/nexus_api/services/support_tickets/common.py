"""What every part of the ticket service shares: errors, names and references."""

from __future__ import annotations

import uuid
from typing import Final

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

#: Prefix of the dictable identifier. "AU" for Auphere, short because it is
#: said out loud. The sequence is F4's.
TICKET_PREFIX: Final = "AU"
TICKET_SEQUENCE: Final = "console_support_ticket_seq"

#: How an operator signs before a partner (D5) when the account has no name.
TEAM_NAME: Final = "Equipo de Auphere"
AUPHERE: Final = "Auphere"


class TicketNotFound(LookupError):
    """Not reachable: foreign, internal, hidden or missing. One answer for all."""


class UploadNotAvailable(LookupError):
    """An upload that is not this person's, or was already used."""


class TicketIsHidden(PermissionError):
    """A reply to the partner on a ticket the partner does not see."""


async def next_ticket_ref(session: AsyncSession) -> str:
    number = await session.scalar(sa.text(f"SELECT nextval('{TICKET_SEQUENCE}')"))
    return f"{TICKET_PREFIX}-{int(number or 0)}"


def console_reader(user_id: str) -> str:
    """The key of a console person in ``ticket_reads`` and ``ticket_uploads``."""
    return f"console:{user_id}"


def operator_uploader(operator_id: uuid.UUID) -> str:
    return f"operator:{operator_id}"


def operator_signature(display_name: str | None) -> str:
    """«Laura de Auphere», or «Equipo de Auphere» without a name (D5)."""
    first = (display_name or "").strip().split()
    return f"{first[0]} de Auphere" if first else TEAM_NAME


def operator_short(display_name: str | None, email: str) -> str:
    """How the panel names an operator: first name, or the e-mail's local part."""
    first = (display_name or "").strip().split()
    return first[0] if first else email.split("@", 1)[0]


__all__ = [
    "AUPHERE",
    "TEAM_NAME",
    "TICKET_PREFIX",
    "TICKET_SEQUENCE",
    "TicketIsHidden",
    "TicketNotFound",
    "UploadNotAvailable",
    "console_reader",
    "next_ticket_ref",
    "operator_short",
    "operator_signature",
    "operator_uploader",
]
