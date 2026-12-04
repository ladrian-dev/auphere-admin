"""Spec 091, T016 — la agenda simulada da al modelo las horas como el servidor real.

Requisito 3.3, ``contracts/tool-outputs.md`` («Simulación de la evaluación»): el
mundo simulado guarda su UTC por dentro, pero lo que ``simulation/registry.py``
devuelve al modelo para ``reservas.*`` y ``find_slots`` tiene las claves del
servidor de verdad, en 12 h y en 24 h: sin ``starts_at``, con ``start_said``,
``end_said`` y ``said`` cuando el negocio dice las horas en 12 h, y sin ellos en
24 h.

Se compara con el esquema de salida de la herramienta en el registro MCP (el
``output_model`` que publica y su ``model_json_schema()``), no con una copia: si la
herramienta de verdad cambia de forma, esto se pone en rojo.

``reservas.services`` queda fuera: no lleva horas, y su forma simulada es propia
desde antes de la 091.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import asdict
from typing import Any

import pytest
from nexus_api.core.tenant_context import tenant_context
from nexus_mcp import MCPRegistry, build_default_registry
from nexus_mcp.base import OutputModel
from nexus_mcp.registry import reset_default_registry

from nexus_worker.simulation.registry import SimulatedRegistry
from nexus_worker.simulation.world import SimService, World

#: Jueves 3 de diciembre de 2026, 08:00 en Caracas y 13:00 en Madrid.
NOW = "2026-12-03T12:00:00+00:00"
#: Abre todos los días de 9:00 a 20:00.
OPEN = [[[540, 1200]] for _ in range(7)]
FRIDAY = "2026-12-04"
CORTE = SimService(id=str(uuid.uuid4()), name="Corte", duration_min=60, bookable=True)
#: Los dos negocios: el formato llega al mundo ya resuelto (``seed_world``).
BUSINESSES: dict[str, dict[str, str]] = {
    "12h": {"timezone": "America/Caracas", "clock": "12h", "language": "es"},
    "24h": {"timezone": "Europe/Madrid", "clock": "24h", "language": "es"},
}
AGENDA = (
    "reservas.find_slots",
    "reservas.create",
    "reservas.list_mine",
    "reservas.reschedule",
    "reservas.confirm_attendance",
    "reservas.cancel",
    "reservas.join_waitlist",
    "reservas.answer_offer",
)


@pytest.fixture(autouse=True)
def tenant() -> Iterator[uuid.UUID]:
    with tenant_context(uuid.uuid4()) as tenant_id:
        yield tenant_id


@pytest.fixture(scope="module")
def real_outputs() -> dict[str, type[OutputModel]]:
    """La salida que declara cada herramienta de Reservas en el registro MCP."""
    reset_default_registry()
    registry = build_default_registry()
    outputs = {name: registry._tools[name].output_model for name in AGENDA}
    reset_default_registry()
    return outputs


def _registry(clock: str) -> SimulatedRegistry:
    world = World.from_dict(
        {
            **BUSINESSES[clock],
            "now": NOW,
            "week": OPEN,
            "services": [asdict(CORTE)],
        }
    )
    return SimulatedRegistry(world, base=MCPRegistry())


async def _call(registry: SimulatedRegistry, name: str, **args: Any) -> dict[str, Any]:
    envelope = await registry.dispatch(name, args, whitelist=AGENDA)
    result = dict(envelope["result"])
    assert result.pop("simulated") is True
    return result


async def _a_day_of_the_agenda(registry: SimulatedRegistry) -> dict[str, dict[str, Any]]:
    """Lo que el modelo lee en una conversación: buscar, reservar, mirar, mover,
    confirmar y cancelar."""
    out: dict[str, dict[str, Any]] = {}
    out["find_slots"] = await _call(
        registry, "reservas.find_slots", date=FRIDAY, service_name="corte"
    )
    out["find_slots_first_free"] = await _call(
        registry, "reservas.find_slots", service_name="corte"
    )
    created = await _call(
        registry,
        "reservas.create",
        date=FRIDAY,
        time="15:00",
        service_name="corte",
        idempotency_key="k-15",
    )
    out["create"] = created
    booking_id = created["booking"]["id"]
    out["list_mine"] = await _call(registry, "reservas.list_mine")
    out["reschedule"] = await _call(
        registry, "reservas.reschedule", booking_id=booking_id, date=FRIDAY, time="16:00"
    )
    out["confirm_attendance"] = await _call(
        registry, "reservas.confirm_attendance", attending=True, booking_id=booking_id
    )
    out["cancel"] = await _call(registry, "reservas.cancel", booking_id=booking_id)
    out["join_waitlist"] = await _call(registry, "reservas.join_waitlist", service_name="corte")
    out["answer_offer"] = await _call(registry, "reservas.answer_offer", accept=True)
    return out


TOOL_OF = {
    "find_slots": "reservas.find_slots",
    "find_slots_first_free": "reservas.find_slots",
    "create": "reservas.create",
    "list_mine": "reservas.list_mine",
    "reschedule": "reservas.reschedule",
    "confirm_attendance": "reservas.confirm_attendance",
    "cancel": "reservas.cancel",
    "join_waitlist": "reservas.join_waitlist",
    "answer_offer": "reservas.answer_offer",
}


def _bookings(result: dict[str, Any]) -> list[dict[str, Any]]:
    if result.get("booking"):
        return [result["booking"]]
    return list(result.get("bookings") or [])


def _keys_anywhere(data: Any) -> set[str]:
    if isinstance(data, dict):
        return set(data) | {k for v in data.values() for k in _keys_anywhere(v)}
    if isinstance(data, list):
        return {k for v in data for k in _keys_anywhere(v)}
    return set()


def _props(model: type[OutputModel], name: str) -> set[str]:
    """Las claves de un modelo anidado, leídas del esquema de salida de la
    herramienta de verdad."""
    return set(model.model_json_schema()["$defs"][name]["properties"])


def _said(props: set[str]) -> set[str]:
    return {k for k in props if k == "said" or k.endswith("_said")}


@pytest.mark.parametrize("clock", ["12h", "24h"])
async def test_the_simulation_returns_exactly_what_the_real_tool_serialises(
    clock: str, real_outputs: dict[str, type[OutputModel]]
) -> None:
    results = await _a_day_of_the_agenda(_registry(clock))

    for step, result in results.items():
        model = real_outputs[TOOL_OF[step]]
        # ``extra="forbid"`` and the real serializer, drop rules included: a key too
        # many, too few or a value the real model would not write is a mismatch.
        assert model.model_validate(result).model_dump(mode="json") == result, step
        assert "starts_at" not in _keys_anywhere(result), step


@pytest.mark.parametrize("clock", ["12h", "24h"])
async def test_a_booking_has_the_keys_of_the_real_booking_brief(
    clock: str, real_outputs: dict[str, type[OutputModel]]
) -> None:
    results = await _a_day_of_the_agenda(_registry(clock))
    props = _props(real_outputs["reservas.create"], "BookingBrief")
    expected = props if clock == "12h" else props - _said(props)

    for step in ("create", "list_mine", "reschedule", "confirm_attendance", "cancel"):
        for booking in _bookings(results[step]):
            assert set(booking) == expected, step


@pytest.mark.parametrize("clock", ["12h", "24h"])
async def test_a_slot_has_the_keys_of_the_real_slot(
    clock: str, real_outputs: dict[str, type[OutputModel]]
) -> None:
    results = await _a_day_of_the_agenda(_registry(clock))
    props = _props(real_outputs["reservas.find_slots"], "SlotOut")
    said = _said(props) if clock == "24h" else set()

    with_date = results["find_slots"]["slots"]
    first_free = results["find_slots_first_free"]["slots"]
    assert with_date and first_free
    for slot in with_date:
        assert set(slot) == props - {"date", "weekday"} - said
    for slot in first_free:
        assert set(slot) == props - said


async def test_in_12h_the_simulation_says_the_hours_as_the_business() -> None:
    results = await _a_day_of_the_agenda(_registry("12h"))

    booking = results["create"]["booking"]
    assert (booking["start"], booking.get("start_said")) == ("15:00", "3:00 p. m.")
    assert (booking["end"], booking.get("end_said")) == ("16:00", "4:00 p. m.")
    moved = results["reschedule"]["booking"]
    assert (moved["start"], moved.get("start_said")) == ("16:00", "4:00 p. m.")
    first = results["find_slots"]["slots"][0]
    assert (first["time"], first.get("said")) == ("09:00", "9:00 a. m.")
    first_free = results["find_slots_first_free"]["slots"][0]
    assert (first_free["time"], first_free.get("said")) == ("09:00", "9:00 a. m.")


async def test_in_24h_the_simulation_reads_as_today_without_the_instant() -> None:
    results = await _a_day_of_the_agenda(_registry("24h"))

    booking = results["create"]["booking"]
    assert (booking["date"], booking["start"], booking["end"]) == (FRIDAY, "15:00", "16:00")
    assert not _said(_keys_anywhere(results)) and "starts_at" not in _keys_anywhere(results)


def test_the_world_keeps_its_clock_between_requests() -> None:
    """El Playground guarda el mundo entre peticiones (``to_dict``/``from_dict``); un
    mundo de antes de la 091, sin reloj, es de 24 h, como hoy."""
    world = _registry("12h").world
    again = World.from_dict(world.to_dict())
    assert (again.to_dict().get("clock"), again.to_dict().get("language")) == ("12h", "es")
    old = World.from_dict({"timezone": "Europe/Madrid", "now": NOW, "week": None})
    assert old.to_dict().get("clock") == "24h"


async def test_what_it_would_have_done_says_the_hour_as_the_business() -> None:
    """«Lo que habría hecho» lo lee una persona en el Playground: la hora en el formato
    del negocio, con «a la» solo para la 1 en 12 h; en 24 h, la frase de siempre."""
    twelve, twenty_four = _registry("12h"), _registry("24h")
    for registry in (twelve, twenty_four):
        for at in ("13:00", "15:00"):
            await _call(
                registry,
                "reservas.create",
                date=FRIDAY,
                time=at,
                service_name="corte",
                idempotency_key=f"k-{at}",
            )

    assert [a.phrase for a in twelve.world.actions] == [
        "Reservar Corte el 04/12/2026 a la 1:00 p. m.",
        "Reservar Corte el 04/12/2026 a las 3:00 p. m.",
    ]
    assert [a.phrase for a in twenty_four.world.actions] == [
        "Reservar Corte el 04/12/2026 a las 13:00",
        "Reservar Corte el 04/12/2026 a las 15:00",
    ]
