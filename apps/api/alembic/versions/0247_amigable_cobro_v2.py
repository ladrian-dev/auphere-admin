"""Amigable Cobro v2: the official figures and the global payment (spec 089)

Revision ID: 0247_amigable_cobro_v2
Revises: 0246_support_tickets_v2
Create Date: 2026-12-03

Four new ``billing.*`` tools and a refresh of five existing ones, upserted
from ``alembic/data/0247_amigable_cobro_v2.json``, which is generated from the
tool registry (not by hand):

- ``billing.portfolio_summary``, ``billing.collection_kpis`` and
  ``billing.client_balance`` read Amigable's own summary and KPIs, so the
  agent stops adding up listing pages (requisitos 1.1 to 2.3).
- ``billing.register_global_payment`` posts a payment that Amigable spreads
  over the client's pending accounts (requisitos 6.1 to 6.5). It is a write:
  ``side_effects=['mutates_db']`` (the Playground intercepts it, a readonly
  admin never gets it) and ``destructive=true``, like the writes of 0046.
- ``list_overdue``, ``get_debtor_by_phone``, ``get_my_debt``, ``find_client``
  and ``create_account`` get their new descriptions and schemas (the
  completeness fields).

Access control for the write, as for 0046: the dispatcher admin gate, the
agent's connector permission and the prompt's confirmation rule. Gating mode
stays ``'always'`` like the other billing tools.

Downgrade deletes the four and puts the five back as 0046 and 0059 left them.
"""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from typing import Any

from sqlalchemy import text

from alembic import op

revision: str = "0247_amigable_cobro_v2"
down_revision: str | Sequence[str] | None = "0246_support_tickets_v2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DATA = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
SNAPSHOT_PATH = os.path.join(_DATA, "0247_amigable_cobro_v2.json")

_NEW_TOOLS = (
    "billing.portfolio_summary",
    "billing.collection_kpis",
    "billing.client_balance",
    "billing.register_global_payment",
)
#: Where each refreshed row was last written before 0247.
_PREVIOUS: dict[str, str] = {
    "billing.list_overdue": "0046_amigable_cobro_tools.json",
    "billing.get_debtor_by_phone": "0046_amigable_cobro_tools.json",
    "billing.get_my_debt": "0046_amigable_cobro_tools.json",
    "billing.create_account": "0046_amigable_cobro_tools.json",
    "billing.find_client": "0059_cobranza_find_client_add_charge.json",
}

_UPSERT = text(
    """
    INSERT INTO tool_catalog (
        name, description, mcp_server,
        input_schema, output_schema,
        side_effects, capability_tags, cost_estimate,
        connector_id, read_only, destructive, requires_consent,
        default_mode
    ) VALUES (
        :name, :description, :mcp_server,
        CAST(:input_schema AS jsonb), CAST(:output_schema AS jsonb),
        CAST(:side_effects AS varchar[]),
        CAST(:capability_tags AS varchar[]),
        CAST('{}' AS jsonb),
        :connector_id, :read_only, :destructive, :requires_consent,
        :default_mode
    )
    ON CONFLICT (name) DO UPDATE SET
        description = EXCLUDED.description,
        input_schema = EXCLUDED.input_schema,
        output_schema = EXCLUDED.output_schema,
        side_effects = EXCLUDED.side_effects,
        capability_tags = EXCLUDED.capability_tags,
        connector_id = EXCLUDED.connector_id,
        read_only = EXCLUDED.read_only,
        destructive = EXCLUDED.destructive,
        requires_consent = EXCLUDED.requires_consent,
        default_mode = EXCLUDED.default_mode
    """
)


def _connector_id() -> Any:
    """The ``amigable_cobro`` row, inserted as 0045 did if it is missing (a test
    database whose per-test cleanup removed it). An existing row is left alone:
    the seed runner owns its values."""
    bind = op.get_bind()
    bind.execute(
        text(
            """
            INSERT INTO connectors (
                slug, display_name, vendor, category, capabilities,
                auth_kind, mcp_server_ref, provider_meta,
                auto_enable_on_connect, auto_enable_destructive,
                consent_link_template_name, status
            ) VALUES (
                'amigable_cobro', 'Amigable Cobro', 'Amacrux Lab', 'billing',
                CAST(:capabilities AS varchar[]),
                'api_key', 'internal:amigable_cobro', CAST('{}' AS jsonb),
                true, false, NULL, 'available'
            )
            ON CONFLICT (slug) DO NOTHING
            """
        ),
        {"capabilities": ["read", "write"]},
    )
    row = bind.execute(text("SELECT id FROM connectors WHERE slug = 'amigable_cobro'")).first()
    if row is None:
        raise RuntimeError("amigable_cobro connector row missing after upsert")
    return row[0]


def _load(filename: str) -> dict[str, dict[str, Any]]:
    with open(os.path.join(_DATA, filename), encoding="utf-8") as fh:
        loaded: dict[str, dict[str, Any]] = json.load(fh)
    return loaded


def _upsert(name: str, spec: dict[str, Any], connector_id: Any) -> None:
    read_only = bool(spec["read_only"])
    op.get_bind().execute(
        _UPSERT,
        {
            "name": name,
            "description": spec["description"],
            "mcp_server": "amigable-cobro-server",
            "input_schema": json.dumps(spec["input_schema"]),
            "output_schema": json.dumps(spec["output_schema"]),
            "side_effects": list(spec["side_effects"]),
            "capability_tags": ["billing", "collections", "read" if read_only else "write"],
            "connector_id": connector_id,
            "read_only": read_only,
            "destructive": bool(spec["destructive"]),
            "requires_consent": True,
            "default_mode": "always",
        },
    )


def upgrade() -> None:
    connector_id = _connector_id()
    for name, spec in _load("0247_amigable_cobro_v2.json").items():
        _upsert(name, spec, connector_id)


def downgrade() -> None:
    op.execute(
        "DELETE FROM tool_catalog WHERE name IN (" + ", ".join(f"'{n}'" for n in _NEW_TOOLS) + ")"
    )
    connector_id = _connector_id()
    for name, filename in _PREVIOUS.items():
        _upsert(name, _load(filename)[name], connector_id)
