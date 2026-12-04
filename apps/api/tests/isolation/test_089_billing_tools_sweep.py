"""Spec 089, T010 — garantía 2 (y la 1, rozada) sobre todas las ``billing.*``.

La lista blanca del agente es el techo (garantía 2), y dentro de ella un admin de
solo lectura no recibe ninguna escritura: el pipeline quita lo que el registro
marca con efecto (``is_side_effecting``). Si el código dice «lectura» y el
catálogo dice «escritura» —o al revés—, la consola, el Playground y el filtro de
solo lectura dejan de decir lo mismo. Un barrido, no una lista: cubre las que
vengan.

- ``side_effects`` del registro coincide con ``read_only`` del catálogo, por
  nombre. El catálogo es lo que dejan las migraciones; se lee de sus
  instantáneas (``alembic/data``), aplicadas en orden como hacen los upsert,
  porque la limpieza por prueba borra las filas con ``connector_id``.
- Para las nueve que lleva la ``0247``, su instantánea es el registro de hoy:
  descripción y esquemas incluidos (se generó desde él).
- El filtro de solo lectura quita exactamente las escrituras.
- Ninguna entrada deja al modelo elegir el negocio, el host ni la credencial
  (garantía 1: el negocio sale de la conexión del cliente, no del modelo).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from nexus_mcp import build_default_registry
from nexus_mcp.servers.amigable_cobro.tools import AMIGABLE_COBRO_TOOLS

pytestmark = [pytest.mark.isolation]

_DATA = Path(__file__).resolve().parents[2] / "alembic" / "data"
#: Las instantáneas que escriben filas ``billing.*``, en el orden de sus migraciones.
_SNAPSHOTS = (
    "0045_amigable_cobro_tools.json",
    "0046_amigable_cobro_tools.json",
    "0058_cobranza_send_reminders.json",
    "0059_cobranza_find_client_add_charge.json",
    "0247_amigable_cobro_v2.json",
)
_FORBIDDEN_INPUTS = {"business_uuid", "business_id", "base_url", "entity_id"}


def _load(name: str) -> dict[str, dict[str, Any]]:
    loaded: dict[str, dict[str, Any]] = json.loads((_DATA / name).read_text(encoding="utf-8"))
    return loaded


def _catalog() -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    for snapshot in _SNAPSHOTS:
        rows.update(_load(snapshot))
    return rows


def _billing_definitions() -> dict[str, Any]:
    """Lo que el registro le enseña al modelo de cada ``billing.*``."""
    registry = build_default_registry()
    names = [n for n in registry.names() if n.startswith("billing.")]
    return {d.name: d for d in registry.get_tool_definitions(names)}


def test_every_billing_tool_is_catalogued_as_what_it_does() -> None:
    registry = build_default_registry()
    names = set(_billing_definitions())
    catalog = _catalog()
    assert "billing.register_global_payment" in names, "el barrido no ve las nuevas"
    missing = sorted(names - catalog.keys())
    assert not missing, f"herramientas sin fila en el catálogo: {missing}"
    mismatched = sorted(
        name
        for name in names
        if registry.is_side_effecting(name) == bool(catalog[name]["read_only"])
        or registry.is_side_effecting(name) != bool(catalog[name]["side_effects"])
    )
    assert not mismatched, f"el catálogo no dice lo mismo que el código: {mismatched}"


def test_the_0247_snapshot_is_todays_registry() -> None:
    definitions = _billing_definitions()
    outputs = {cls.name: cls.output_model.model_json_schema() for cls in AMIGABLE_COBRO_TOOLS}
    registry = build_default_registry()
    snapshot = _load("0247_amigable_cobro_v2.json")
    assert len(snapshot) == 9
    for name, row in snapshot.items():
        assert row["description"] == definitions[name].description, name
        assert row["input_schema"] == definitions[name].parameters, name
        assert row["output_schema"] == outputs[name], name
        assert row["destructive"] is registry.is_side_effecting(name), name


def test_a_readonly_admin_gets_every_read_and_no_write() -> None:
    registry = build_default_registry()
    names = set(_billing_definitions())
    kept = {name for name in names if not registry.is_side_effecting(name)}
    reads = {name for name, row in _catalog().items() if name in names and row["read_only"]}
    assert kept == reads
    assert "billing.register_global_payment" not in kept
    assert {
        "billing.portfolio_summary",
        "billing.collection_kpis",
        "billing.client_balance",
    } <= kept


def test_no_billing_tool_lets_the_model_pick_the_business_or_the_key() -> None:
    offenders = {
        name: sorted(props & _FORBIDDEN_INPUTS)
        for name, definition in _billing_definitions().items()
        if (props := set((definition.parameters or {}).get("properties") or {})) & _FORBIDDEN_INPUTS
    }
    assert not offenders, offenders
