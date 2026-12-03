"""Spec 091, T014 — ningún instante UTC llega al modelo (requisito 3.3, research D5).

El barrido de ``contracts/tool-outputs.md``: recorre el registro MCP entero, cada
``output_model`` y sus modelos anidados. Un campo ``datetime`` solo puede ser uno
del inventario cerrado (techo 5): el ``run_at`` de un recordatorio y los
``starts_at``/``ends_at`` de ``booking.*``. Y cada uno sale de su herramienta con
el desfase del negocio: ``-04:00`` en Caracas, nunca ``Z`` ni ``+00:00``.

Falla el día que alguien devuelva al modelo un instante UTC, que es lo que hacía
``starts_at`` al lado de la hora local: el modelo lo leía y decía las 19:00.
"""

from __future__ import annotations

import types
import typing
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from nexus_api.core.tenant_context import customer_context, tenant_context
from nexus_api.db.models import (
    AppointmentStatus,
    BusinessProfile,
    Conversation,
    Tenant,
)
from pydantic import BaseModel

from nexus_mcp.registry import build_default_registry, reset_default_registry
from nexus_mcp.servers.booking import tools as booking_tools
from nexus_mcp.servers.notification import tools as notification_tools
from nexus_mcp.servers.notification.tools import ReminderPolicy

pytestmark = [pytest.mark.unit]

#: El inventario cerrado. Solo se encoge: un instante nuevo hacia el modelo se
#: discute en la spec, no se añade aquí.
INVENTORY: frozenset[str] = frozenset(
    {
        "ScheduleReminderOutput.run_at",
        "AvailableSlot.starts_at",
        "AvailableSlot.ends_at",
        "AppointmentBrief.starts_at",
        "AppointmentBrief.ends_at",
    }
)
CEILING = 5


def _types(annotation: Any) -> Iterator[Any]:
    """Los tipos dentro de una anotación: ``X | None``, ``list[X]``,
    ``dict[str, X]``, ``Annotated[X, …]``…"""
    if typing.get_origin(annotation) is None and not isinstance(annotation, types.UnionType):
        yield annotation
        return
    for arg in typing.get_args(annotation):
        yield from _types(arg)


def _instants(model: type[BaseModel], seen: set[type[BaseModel]]) -> Iterator[str]:
    if model in seen:
        return
    seen.add(model)
    for name, info in model.model_fields.items():
        for kind in _types(info.annotation):
            if not isinstance(kind, type):
                continue
            if issubclass(kind, datetime):
                yield f"{model.__name__}.{name}"
            elif issubclass(kind, BaseModel):
                yield from _instants(kind, seen)


@pytest.fixture
def registry_outputs() -> Iterator[list[type[BaseModel]]]:
    reset_default_registry()
    registry = build_default_registry()
    tools = [registry._tools[n] for n in registry.names()]
    tools += [registry._internal_tools[n] for n in registry.internal_names()]
    yield [t.output_model for t in tools]
    reset_default_registry()


def test_no_output_carries_an_instant_outside_the_inventory(
    registry_outputs: list[type[BaseModel]],
) -> None:
    seen: set[type[BaseModel]] = set()
    found = {f for model in registry_outputs for f in _instants(model, seen)}

    assert len(INVENTORY) <= CEILING
    assert found - INVENTORY == set(), "an instant to the model: give the local hour instead"
    assert found == INVENTORY, "a field left the inventory: shrink it"


# ── cada entrada, con el desfase del negocio ────────────────────────────────


class _Result:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> _Result:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def scalar_one_or_none(self) -> Any:
        return self._rows[0] if self._rows else None


class _Session:
    """Un negocio en Caracas. La base devuelve los instantes en UTC."""

    def __init__(self, rows: list[Any] | None = None, **objects: Any) -> None:
        self.objects: dict[type, Any] = {
            Tenant: SimpleNamespace(timezone="America/Caracas"),
            BusinessProfile: SimpleNamespace(
                timezone="America/Caracas", country="VE", time_format="12h"
            ),
            Conversation: objects.get("conversation"),
        }
        self.rows = rows or []
        self.added: list[Any] = []

    async def get(self, model: type, _key: Any) -> Any:
        return self.objects.get(model)

    async def execute(self, *_a: Any, **_kw: Any) -> _Result:
        return _Result(self.rows)

    def add(self, obj: Any) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        for obj in self.added:
            obj.id = obj.id or uuid.uuid4()

    async def refresh(self, obj: Any) -> None:
        obj.run_at = obj.run_at.astimezone(UTC)


def _use(monkeypatch: pytest.MonkeyPatch, module: ModuleType, session: _Session) -> None:
    @asynccontextmanager
    async def fake_tool_session() -> AsyncIterator[_Session]:
        yield session

    monkeypatch.setattr(module, "tool_session", fake_tool_session)


UTC_START = datetime(2026, 12, 4, 19, 0, tzinfo=UTC)


async def _reminder(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    conv = SimpleNamespace(id=uuid.uuid4(), customer_id=uuid.uuid4())
    _use(monkeypatch, notification_tools, _Session(conversation=conv))
    policy = ReminderPolicy(frozenset({"recordatorio"}), per_customer_per_day=3, days_ahead=30)

    async def fake_policy(*_a: Any) -> ReminderPolicy:
        return policy

    async def no_quota(*_a: Any, **_kw: Any) -> None:
        return None

    monkeypatch.setattr(notification_tools, "_reminder_policy", fake_policy)
    monkeypatch.setattr(notification_tools, "_assert_reminder_quota", no_quota)
    env = await notification_tools.ScheduleReminder().invoke(
        {
            "conversation_id": str(conv.id),
            "run_at": UTC_START.isoformat(),
            "template_name": "recordatorio",
        }
    )
    return dict(env["result"])


async def _slot(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    _use(monkeypatch, booking_tools, _Session())

    async def fake_free_slots(*_a: Any, **_kw: Any) -> list[Any]:
        return [(UTC_START, UTC_START + timedelta(minutes=30), None)]

    async def not_a_sibling(*_a: Any) -> bool:
        return False

    monkeypatch.setattr(booking_tools, "find_free_slots", fake_free_slots)
    monkeypatch.setattr(booking_tools, "_sibling_service", not_a_sibling)
    env = await booking_tools.CheckAvailability().invoke(
        {"on_date": "2026-12-04", "service_name": "corte"}
    )
    [slot] = env["result"]["slots"]
    return dict(slot)


async def _appointment(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    row = SimpleNamespace(
        id=uuid.uuid4(),
        starts_at=UTC_START,
        ends_at=UTC_START + timedelta(minutes=30),
        service_name="Corte",
        barber_id=None,
        status=AppointmentStatus.BOOKED,
        price_cents=1500,
        currency="USD",
    )
    _use(monkeypatch, booking_tools, _Session(rows=[row]))
    env = await booking_tools.GetAppointments().invoke({})
    [appt] = env["result"]["appointments"]
    return dict(appt)


Producer = Callable[[pytest.MonkeyPatch], Awaitable[dict[str, Any]]]
#: Quién produce cada entrada del inventario, por el camino de la herramienta.
PRODUCERS: dict[str, tuple[Producer, str]] = {
    "ScheduleReminderOutput.run_at": (_reminder, "run_at"),
    "AvailableSlot.starts_at": (_slot, "starts_at"),
    "AvailableSlot.ends_at": (_slot, "ends_at"),
    "AppointmentBrief.starts_at": (_appointment, "starts_at"),
    "AppointmentBrief.ends_at": (_appointment, "ends_at"),
}


def test_every_entry_of_the_inventory_is_checked() -> None:
    assert set(PRODUCERS) == INVENTORY


@pytest.mark.parametrize("entry", sorted(INVENTORY))
async def test_each_instant_leaves_with_the_offset_of_the_business(
    entry: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    produce, key = PRODUCERS[entry]
    with tenant_context(uuid.uuid4()), customer_context(uuid.uuid4()):
        out = await produce(monkeypatch)

    value = out[key]
    assert value.endswith("-04:00"), f"{entry} = {value!r}"
    # El mismo instante (o el final, 30 min después), solo que dicho en Caracas.
    assert datetime.fromisoformat(value) - UTC_START in (timedelta(0), timedelta(minutes=30))
    assert value.startswith("2026-12-04T15:"), value  # las 19:00 UTC, dichas en Caracas
