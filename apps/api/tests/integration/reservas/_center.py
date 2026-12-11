"""Spec 100: el doble de Google con lo que pide el calendario del centro: eventos con
título y la lectura de los que llevan la marca del centro."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from nexus_api.services.reservations import calendar_sync
from nexus_api.services.reservations.calendar_sync import Busy, Connection
from tests.integration.reservas.test_calendario_por_profesional import Accounts


@dataclass
class Written:
    calendar_id: str
    start: datetime
    end: datetime
    title: str
    description: str
    timezone: str
    connection_id: str


class CenterAccounts(Accounts):
    """Accounts, más los eventos del centro: ``center[(calendario, evento)]``."""

    def __init__(self) -> None:
        super().__init__()
        self.center: dict[tuple[str, str], Written] = {}

    async def create_event(
        self,
        conn: Connection,
        calendar_id: str,
        start: datetime,
        end: datetime,
        *,
        title: str,
        description: str,
        timezone: str,
    ) -> str:
        self._guard(conn)
        if self.hang:
            import asyncio

            await asyncio.sleep(3600)
        self.calls.append(("create_event", conn.connection_id))
        event_id = f"ce-{len(self.calls)}"
        self.center[(calendar_id, event_id)] = Written(
            calendar_id, start, end, title, description, timezone, conn.connection_id
        )
        return event_id

    async def marked_events(
        self, conn: Connection, calendar_id: str, start: datetime, end: datetime, *, tz: Any
    ) -> list[Busy]:
        self._guard(conn)
        self.calls.append(("read_center", conn.connection_id))
        if calendar_id in self.gone:
            raise calendar_sync.GoogleCalendarError("404 Not Found", kind="not_found")
        out: list[Busy] = []
        for (cal, event_id), ev in self.center.items():
            if cal != calendar_id or not ev.description.startswith(calendar_sync.CENTER_MARK):
                continue
            out.append(
                Busy(
                    ev.start,
                    ev.end,
                    event_id,
                    ev.description.removeprefix(calendar_sync.CENTER_MARK),
                )
            )
        return out

    async def delete_busy(self, conn: Connection, calendar_id: str, event_id: str) -> None:
        await super().delete_busy(conn, calendar_id, event_id)
        self.center.pop((calendar_id, event_id), None)

    def titles(self, calendar_id: str | None = None) -> list[str]:
        return sorted(
            ev.title for (cal, _), ev in self.center.items() if calendar_id in (None, cal)
        )


__all__ = ["CenterAccounts", "Written"]
