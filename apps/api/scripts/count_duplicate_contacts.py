"""Spec 086 (5.6, T050) — count the duplicated contacts of every client. Read only.

BE-2 left duplicated contacts (a booking made by hand with the phone of someone who
already wrote ended up in a new contact). Luis decided on 2026-11-29 to count them
and leave them: nothing is merged or hidden, and the result is not shown to
partners (``services/contacts/duplicates.py``).

It only reads. It goes to the DIRECT database, like Alembic and
``release_out_of_audience_waits.py``. A client that fails is logged and skipped.

Usage::

    uv run --directory apps/api python scripts/count_duplicate_contacts.py
"""

from __future__ import annotations

import asyncio
import sys

import structlog
from sqlalchemy.ext.asyncio import async_sessionmaker

from nexus_api.db.base import dispose_engine, get_direct_engine
from nexus_api.logging import configure_logging
from nexus_api.services.contacts import duplicates

log = structlog.get_logger(__name__)


async def main() -> int:
    factory = async_sessionmaker(get_direct_engine(), expire_on_commit=False)
    try:
        counts = await duplicates.run(factory)
    except Exception as exc:
        log.error("contacts.duplicates.crashed", error=type(exc).__name__)
        print(f"duplicate contacts: crashed ({type(exc).__name__})")
        return 1
    finally:
        await dispose_engine()
    print(f"{'tenant_id':36}  {'slug':30}  {'groups':>6}  {'contacts':>8}")
    for row in counts:
        print(f"{row.tenant_id!s:36}  {row.slug[:30]:30}  {row.groups:>6}  {row.contacts:>8}")
    total = sum(r.groups for r in counts)
    print(f"duplicate contacts: clients_with_duplicates={len(counts)} groups={total}")
    return 0


if __name__ == "__main__":
    configure_logging()
    sys.exit(asyncio.run(main()))
