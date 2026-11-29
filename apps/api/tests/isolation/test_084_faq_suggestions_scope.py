"""Garantías 1 (RLS) y 7 (el modelo solo ve su tenant) sobre las preguntas sugeridas —
spec 084 (T004, requisitos 7.1 y 7.2).

El constructor del cliente lee ahora lo pendiente, lo descartado y lo quitado del cliente
para dárselo al modelo y para no repetirlo. Se prueba el cruce mirando el otro lado:

- el cliente B (de otro partner) tiene una pregunta confirmada, una quitada, una propuesta
  pendiente y una descartada; el constructor de A no recibe ninguna de ellas y propone en A
  esas mismas preguntas sin descartarlas;
- «Sugerir otra» con el ``ref`` de B desde el partner A da el 404 opaco, idéntico al de un
  ``ref`` que no existe, y en B no queda ningún trabajo.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.models import Job
from nexus_api.db.models.business import BusinessFaq, BusinessSuggestion

from ..integration.builder._builder_world import FakeBuilder
from ..integration.builder.test_084_faq_suggestions import faq_rows, one_more, run, settle
from ..integration.business._business_world import new_business

pytestmark = [pytest.mark.asyncio, pytest.mark.isolation]

THEIRS = ("¿Hay aparcamiento?", "¿Abrís en agosto?", "¿Hacéis envíos?", "¿Tenéis WiFi?")


async def test_what_another_client_has_or_has_seen_never_reaches_this_builder(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any], fake_redis: Any
) -> None:
    a = await new_business(client, db_session, console_world, name="Barbería A", label="a")
    b = await new_business(client, db_session, console_world, name="Barbería B", label="b")
    await settle(fake_redis)
    async with tenant_scoped_session(db_session, b.tenant_id):
        db_session.add_all(
            [
                BusinessFaq(tenant_id=b.tenant_id, q=THEIRS[0], a="Sí.", position=10),
                BusinessFaq(
                    tenant_id=b.tenant_id,
                    q=THEIRS[1],
                    a="No.",
                    position=11,
                    archived_at=sa.func.now(),
                ),
                BusinessSuggestion(
                    tenant_id=b.tenant_id,
                    pointer="/faqs/-",
                    proposed_value={"q": THEIRS[2], "a": "No."},
                    source="builder",
                    decision="discarded",
                    decided_at=datetime.now(UTC),
                    decided_by="test",
                ),
                BusinessSuggestion(
                    tenant_id=b.tenant_id,
                    pointer="/faqs/-",
                    proposed_value={"q": THEIRS[3], "a": "Sí."},
                    source="web",
                ),
            ]
        )
    before = {r.id for r in await faq_rows(db_session, a)}
    job_id = await one_more(client, a)
    model = FakeBuilder(reply={"faqs": [{"q": q, "a": "Respuesta."} for q in THEIRS]})
    await run(fake_redis, model)
    done = (await client.get(f"/console/jobs/{job_id}", headers=a.headers())).json()
    assert done["status"] == "done", done

    prompt = model.prompt
    for question in THEIRS:
        assert question not in prompt, question
    # Lo de B no descarta nada en A: la primera candidata entra.
    new = [r for r in await faq_rows(db_session, a) if r.id not in before]
    assert [r.proposed_value["q"] for r in new] == [THEIRS[0]]


async def test_one_more_with_the_ref_of_another_partner_is_a_404_and_leaves_nothing(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any], fake_redis: Any
) -> None:
    a = await new_business(client, db_session, console_world, name="Barbería A", label="a")
    b = await new_business(client, db_session, console_world, name="Barbería B", label="b")
    await settle(fake_redis)
    async with tenant_scoped_session(db_session, b.tenant_id):
        jobs_before = await db_session.scalar(
            sa.select(sa.func.count()).select_from(Job).where(Job.kind == "client_builder")
        )
    crossed = await client.post(
        f"/console/clients/{b.ref}/business/builder", json={"only": "faq"}, headers=a.headers()
    )
    unknown = await client.post(
        "/console/clients/no-such-client/business/builder",
        json={"only": "faq"},
        headers=a.headers(),
    )
    assert crossed.status_code == unknown.status_code == 404
    assert crossed.json() == unknown.json()
    async with tenant_scoped_session(db_session, b.tenant_id):
        assert (
            await db_session.scalar(
                sa.select(sa.func.count()).select_from(Job).where(Job.kind == "client_builder")
            )
            == jobs_before
        )
