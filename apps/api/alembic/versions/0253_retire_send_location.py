"""Bug ``ubicacion-sale-como-texto`` (2026-12-10) — retire ``notification.send_location``.

The tool stored its location as the marker ``[location:lat=…,lon=…]Nombre``, the
dispatcher has no location send path, and the customer received that marker as
text. Its coordinates came from the model: a location of the ficha has none.

Luis decided the address goes as text, from the ficha. The runtime no longer
offers the tool (``_NOT_OFFERED_TOOLS``); this marks it ``deprecated`` so the
console and the builder stop offering it to add. An agent that already has it
keeps validating (``held_tools``), as ``booking.*`` did with 0205.

Revision ID: 0253_retire_send_location
Revises: 0252_center_calendar
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0253_retire_send_location"
down_revision: str | Sequence[str] | None = "0252_center_calendar"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TOOL = "notification.send_location"


def upgrade() -> None:
    op.get_bind().execute(
        sa.text(
            "UPDATE tool_catalog SET status = 'deprecated', updated_at = now() WHERE name = :name"
        ),
        {"name": TOOL},
    )


def downgrade() -> None:
    op.get_bind().execute(
        sa.text("UPDATE tool_catalog SET status = 'active', updated_at = now() WHERE name = :name"),
        {"name": TOOL},
    )
