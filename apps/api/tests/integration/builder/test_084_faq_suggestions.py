"""Spec 084 (T003 y T005) — preguntas frecuentes sugeridas, pocas, distintas y a petición.

Con el trabajo ``client_builder`` de verdad y un constructor falso:

- una pasada deja como mucho 2, en el orden del modelo (1.1, 1.2, 1.4);
- no vuelve nada que repita, normalizado, lo que el cliente tiene o ya vio (2.1, 2.2), y
  el modelo recibe lo pendiente y lo descartado (2.3);
- lo propuesto es ``{q, a}``, sin ``suggested`` (6.1), y lo viejo con ``suggested`` sigue
  funcionando (6.2);
- dos escrituras a la vez no dejan la misma pregunta (2.5);
- «Sugerir otra» es la misma ruta con ``{"only": "faq"}``: una sola, sin políticas ni
  agentes, sin duplicar el trabajo, medida como el constructor y sin partida, nada
  (requisitos 3.9, 4 y 5).
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models import Job
from nexus_api.db.models.business import BusinessFaq, BusinessSuggestion
from nexus_api.services.business.writes import drain_after_commit

from ..business._business_world import Biz, new_business, read
from ._builder_world import FakeBuilder

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


def _faqs(*questions: str) -> dict[str, Any]:
    return {
        "policies": {"cancellation": "Avisa con 24 horas."},
        "faqs": [{"q": q, "a": f"Respuesta a {q}"} for q in questions],
        "agents": [{"name": "Atención", "description": "Responde dudas con la ficha."}],
    }


class Sleeps:
    async def __call__(self, _seconds: float) -> None:
        return None


async def run(fake_redis: Any, builder: FakeBuilder | None) -> int:
    from nexus_worker.jobs import DbJobStore, JobRegistry, drain_once
    from nexus_worker.jobs.handlers.client_builder import make_client_builder_handler
    from nexus_worker.jobs.handlers.sector_identify import make_sector_identify_handler

    registry = JobRegistry()
    registry.register(
        "sector_identify",
        make_sector_identify_handler(complete_factory=lambda _t: None),
        timeout_s=30,
    )
    registry.register(
        "client_builder",
        make_client_builder_handler(complete_factory=lambda _t: builder, sleep=Sleeps()),
        timeout_s=60,
    )
    ran = await drain_once(fake_redis, registry=registry, store=DbJobStore())
    await drain_after_commit()
    return ran


async def settle(fake_redis: Any) -> None:
    """La identificación del sector, que encola la pasada del constructor, y esa pasada,
    sin modelo (deja las preguntas del sector)."""
    for _ in range(3):
        if not await run(fake_redis, None):
            return


async def builder_jobs(db_session: AsyncSession, biz: Biz) -> list[Job]:
    async with tenant_scoped_session(db_session, biz.tenant_id):
        rows = (
            await db_session.scalars(
                sa.select(Job)
                .where(Job.kind == "client_builder")
                .order_by(Job.created_at, Job.id)
                .execution_options(populate_existing=True)
            )
        ).all()
    return list(rows)


async def faq_rows(db_session: AsyncSession, biz: Biz) -> list[BusinessSuggestion]:
    async with tenant_scoped_session(db_session, biz.tenant_id):
        rows = (
            await db_session.scalars(
                sa.select(BusinessSuggestion)
                .where(BusinessSuggestion.pointer == "/faqs/-")
                .order_by(BusinessSuggestion.created_at, BusinessSuggestion.id)
                .execution_options(populate_existing=True)
            )
        ).all()
    return list(rows)


async def full_pass(client: Any, biz: Biz, fake_redis: Any, builder: FakeBuilder) -> dict[str, Any]:
    resp = await client.post(f"{biz.url}/builder", headers=biz.headers())
    assert resp.status_code == 202, resp.text
    await run(fake_redis, builder)
    job = await client.get(f"/console/jobs/{resp.json()['job_id']}", headers=biz.headers())
    body: dict[str, Any] = job.json()
    assert body["status"] == "done", body
    return body


async def one_more(client: Any, biz: Biz) -> str:
    resp = await client.post(f"{biz.url}/builder", json={"only": "faq"}, headers=biz.headers())
    assert resp.status_code == 202, resp.text
    job_id: str = resp.json()["job_id"]
    return job_id


async def seed(db_session: AsyncSession, biz: Biz) -> None:
    """Todo lo que el cliente ya tiene o ya vio, escrito de una forma; el modelo lo
    devolverá de otra."""
    tenant = biz.tenant_id
    async with tenant_scoped_session(db_session, tenant):
        db_session.add_all(
            [
                BusinessFaq(tenant_id=tenant, q="¿Hay aparcamiento?", a="Sí.", position=0),
                BusinessFaq(
                    tenant_id=tenant, q="¿Aceptáis niños?", a="Sí.", suggested=True, position=1
                ),
                BusinessFaq(
                    tenant_id=tenant,
                    q="¿Abrís en agosto?",
                    a="No.",
                    position=2,
                    archived_at=sa.func.now(),
                ),
                BusinessSuggestion(
                    tenant_id=tenant,
                    pointer="/faqs/-",
                    proposed_value={"q": "¿Se puede pagar con tarjeta?", "a": "Sí."},
                    source="web",
                ),
                BusinessSuggestion(
                    tenant_id=tenant,
                    pointer="/faqs/-",
                    proposed_value={"q": "¿Hacéis envíos?", "a": "No.", "suggested": True},
                    source="builder",
                    decision="discarded",
                    decided_at=datetime.now(UTC),
                    decided_by="test",
                ),
                BusinessSuggestion(
                    tenant_id=tenant,
                    pointer="/faqs/-",
                    proposed_value={"q": "¿Hay que pedir cita?", "a": "Sí.", "suggested": True},
                    source="builder",
                    decision="edited",
                    decided_at=datetime.now(UTC),
                    decided_by="test",
                ),
            ]
        )


@pytest.fixture
async def biz(client: Any, db_session: AsyncSession, console_world: dict[str, Any]) -> Biz:
    return await new_business(client, db_session, console_world, name="Barbería Cultor")


# ── Historia 1: pocas y distintas ──────────────────────────────────────────


async def test_a_pass_leaves_at_most_two_in_the_order_of_the_model(
    client: Any, db_session: AsyncSession, biz: Biz, fake_redis: Any
) -> None:
    await settle(fake_redis)
    for row in await faq_rows(db_session, biz):
        await client.post(
            f"{biz.url}/suggestions/{row.id}/decide",
            json={"decision": "discard"},
            headers=biz.headers(),
        )
    before = {r.id for r in await faq_rows(db_session, biz)}
    model = FakeBuilder(reply=_faqs("¿Uno?", "¿Dos?", "¿Tres?", "¿Cuatro?", "¿Cinco?"))
    job = await full_pass(client, biz, fake_redis, model)
    new = [r for r in await faq_rows(db_session, biz) if r.id not in before]
    # Las dos primeras (las filas de una pasada comparten la hora: sin orden entre ellas).
    assert sorted(r.proposed_value["q"] for r in new) == ["¿Dos?", "¿Uno?"]
    assert all(set(r.proposed_value) == {"q", "a"} for r in new)
    assert len(job["result"]["sections"]["faqs"]) == 2
    # 1.3: le pide pocas.
    assert "como mucho 3" in model.calls[-1][0]["content"]


async def test_nothing_the_client_has_or_has_seen_comes_back_written_another_way(
    client: Any, db_session: AsyncSession, biz: Biz, fake_redis: Any
) -> None:
    await settle(fake_redis)
    for row in await faq_rows(db_session, biz):
        await client.post(
            f"{biz.url}/suggestions/{row.id}/decide",
            json={"decision": "discard"},
            headers=biz.headers(),
        )
    await seed(db_session, biz)
    before = {r.id for r in await faq_rows(db_session, biz)}
    model = FakeBuilder(
        reply=_faqs(
            "¿hay APARCAMIENTO",  # confirmada
            "Aceptais ninos?",  # guardada como sugerida
            "¿Abrís en agosto??",  # quitada
            "¿Se puede pagar con tarjeta",  # pendiente, leída de la web
            "¿Haceis envios?",  # descartada (forma vieja, con suggested)
            "¿Hay que pedir cita?",  # editada
            "¿Tenéis WiFi?",
            "¿tenéis wifi?",  # repetida en la misma pasada
        )
    )
    job = await full_pass(client, biz, fake_redis, model)
    new = [r for r in await faq_rows(db_session, biz) if r.id not in before]
    assert [r.proposed_value["q"] for r in new] == ["¿Tenéis WiFi?"]
    discarded = job["result"]["discarded"]
    assert len([d for d in discarded if "ya" in d]) == 7, discarded
    # 2.3: el modelo vio lo pendiente y lo descartado (también lo quitado).
    prompt = model.calls[-1][-1]["content"]  # lo que lee el modelo como dato, sin el sistema
    assert "<pendientes>\n- ¿Se puede pagar con tarjeta?" in prompt
    descartadas = prompt.split("<descartadas>")[1].split("</descartadas>")[0]
    assert "¿Hacéis envíos?" in descartadas and "¿Abrís en agosto?" in descartadas


async def test_what_is_proposed_carries_no_second_mark(
    client: Any, db_session: AsyncSession, biz: Biz, fake_redis: Any
) -> None:
    await settle(fake_redis)
    rows = await faq_rows(db_session, biz)
    assert rows and all("suggested" not in r.proposed_value for r in rows)
    # 6.2: una pendiente de antes, con la marca, se sigue confirmando al aceptarla.
    async with tenant_scoped_session(db_session, biz.tenant_id):
        old = BusinessSuggestion(
            tenant_id=biz.tenant_id,
            pointer="/faqs/-",
            proposed_value={"q": "¿Hay descuento?", "a": "Los martes.", "suggested": True},
            source="builder",
        )
        db_session.add(old)
    accepted = await client.post(
        f"{biz.url}/suggestions/{old.id}/decide",
        json={"decision": "accept"},
        headers=biz.headers(),
    )
    assert accepted.status_code == 200, accepted.text
    faqs = (await read(client, biz, "/faqs"))["items"]
    assert [f["suggested"] for f in faqs if f["q"] == "¿Hay descuento?"] == [False]


async def test_two_writes_at_once_do_not_leave_the_same_question(
    db_session: AsyncSession, biz: Biz
) -> None:
    from nexus_api.services.builder.client_profile import write_proposals

    sm = get_sessionmaker()

    async def write() -> dict[str, Any]:
        async with sm() as session, tenant_scoped_session(session, biz.tenant_id):
            out = await write_proposals(
                session, {"faqs": [{"q": "¿Hay cambiador?", "a": "Sí."}]}, only="faq"
            )
            await asyncio.sleep(0.2)  # la primera sigue abierta mientras la otra llega
            return out

    await asyncio.gather(write(), write())
    rows = [
        r for r in await faq_rows(db_session, biz) if r.proposed_value["q"] == "¿Hay cambiador?"
    ]
    assert len(rows) == 1


# ── Historia 2: «Sugerir otra» ─────────────────────────────────────────────


async def test_one_more_is_the_same_job_for_a_single_question(
    client: Any, db_session: AsyncSession, biz: Biz, fake_redis: Any
) -> None:
    await settle(fake_redis)
    agents_before = (
        await client.get(f"/console/clients/{biz.ref}/suggested-agents", headers=biz.headers())
    ).json()["agents"]
    async with tenant_scoped_session(db_session, biz.tenant_id):
        policies_before = await db_session.scalar(
            sa.select(sa.func.count())
            .select_from(BusinessSuggestion)
            .where(BusinessSuggestion.pointer.like("/policies/%"))
        )
    before = {r.id for r in await faq_rows(db_session, biz)}

    job_id = await one_more(client, biz)
    # 4.2: con uno en cola, el mismo; no se encola (ni se paga) otro.
    assert await one_more(client, biz) == job_id
    job = next(j for j in await builder_jobs(db_session, biz) if str(j.id) == job_id)
    assert job.progress["input"] == {"only": "faq", "reason": "another"}

    model = FakeBuilder(reply={"faqs": [{"q": "¿Uno?", "a": "A."}, {"q": "¿Dos?", "a": "B."}]})
    await run(fake_redis, model)
    done = (await client.get(f"/console/jobs/{job_id}", headers=biz.headers())).json()
    assert done["status"] == "done", done
    new = [r for r in await faq_rows(db_session, biz) if r.id not in before]
    assert [r.proposed_value for r in new] == [{"q": "¿Uno?", "a": "A."}]
    assert done["result"]["sections"] == {"policies": [], "faqs": [str(new[0].id)]}
    # Solo preguntas: ni políticas ni agentes.
    assert '"policies"' not in model.calls[-1][0]["content"]
    async with tenant_scoped_session(db_session, biz.tenant_id):
        assert (
            await db_session.scalar(
                sa.select(sa.func.count())
                .select_from(BusinessSuggestion)
                .where(BusinessSuggestion.pointer.like("/policies/%"))
            )
            == policies_before
        )
    agents_after = (
        await client.get(f"/console/clients/{biz.ref}/suggested-agents", headers=biz.headers())
    ).json()["agents"]
    assert agents_after == agents_before

    # 5.1: medido como el constructor.
    entries = [e[1] for e in await fake_redis.xrange("nexus:usage")]
    (fields,) = [e for e in entries if e.get("turn_id") == f"job:{job_id}"]
    assert fields["source"] == "builder"
    assert {e["task"] for e in json.loads(fields["events"])} == {"build"}


async def test_without_a_model_one_more_is_the_first_of_the_sector_that_is_new(
    client: Any, db_session: AsyncSession, biz: Biz, fake_redis: Any
) -> None:
    await settle(fake_redis)
    offline = [r.proposed_value["q"] for r in await faq_rows(db_session, biz)]
    assert offline, "la pasada sin modelo deja las del sector"
    job_id = await one_more(client, biz)
    await run(fake_redis, None)
    done = (await client.get(f"/console/jobs/{job_id}", headers=biz.headers())).json()
    # Las del sector ya están: no queda ninguna nueva, y lo dice.
    assert done["status"] == "done" and done["result"]["sections"]["faqs"] == []
    assert [r.proposed_value["q"] for r in await faq_rows(db_session, biz)] == offline


async def test_a_one_more_left_queued_and_never_picked_is_not_reused_forever(
    client: Any, db_session: AsyncSession, biz: Biz, fake_redis: Any
) -> None:
    """Si avisar al worker falló, el trabajo se queda en cola sin que nadie lo coja: pasado
    un rato, otro clic encola uno nuevo en vez de devolver ese para siempre."""
    await settle(fake_redis)
    stale = await one_more(client, biz)
    async with tenant_scoped_session(db_session, biz.tenant_id):
        await db_session.execute(
            sa.update(Job)
            .where(Job.id == uuid.UUID(stale))
            .values(created_at=sa.func.now() - sa.text("interval '5 minutes'"))
        )
        await db_session.commit()
    fresh = await one_more(client, biz)
    assert fresh != stale
    # Y el nuevo sí se reutiliza mientras está reciente (4.2).
    assert await one_more(client, biz) == fresh


async def test_one_more_does_not_count_as_the_pass_of_this_ficha(
    client: Any, db_session: AsyncSession, biz: Biz, fake_redis: Any
) -> None:
    from nexus_api.services.builder.client_profile import launch_client_builder

    await settle(fake_redis)
    await one_more(client, biz)
    async with tenant_scoped_session(db_session, biz.tenant_id):
        # La pasada de esta ficha ya se hizo: «Sugerir otra» no la sustituye ni la repite.
        assert await launch_client_builder(db_session, reason="sector") is None
        await db_session.execute(
            sa.update(Job)
            .where(Job.kind == "client_builder", Job.progress["input"]["only"].is_(None))
            .values(status="failed", error_code="builder_unavailable")
        )
    async with tenant_scoped_session(db_session, biz.tenant_id):
        # Sin la pasada hecha, el «Sugerir otra» en cola no la bloquea.
        assert await launch_client_builder(db_session, reason="sector") is not None


async def test_without_build_room_nothing_is_queued(
    client: Any,
    db_session: AsyncSession,
    biz: Biz,
    fake_redis: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nexus_api.services.wallet import build_budget
    from nexus_api.services.wallet.bags import WalletError

    await settle(fake_redis)
    before = len(await builder_jobs(db_session, biz))

    async def exhausted(_partner_id: uuid.UUID) -> None:
        raise WalletError("build_budget_exhausted", 402)

    monkeypatch.setattr(build_budget, "require_room_for_partner", exhausted)
    resp = await client.post(f"{biz.url}/builder", json={"only": "faq"}, headers=biz.headers())
    assert resp.status_code == 402
    assert resp.json()["detail"]["code"] == "build_budget_exhausted"
    assert len(await builder_jobs(db_session, biz)) == before


async def test_a_model_that_does_not_answer_writes_nothing(
    client: Any, db_session: AsyncSession, biz: Biz, fake_redis: Any
) -> None:
    await settle(fake_redis)
    before = {r.id for r in await faq_rows(db_session, biz)}
    job_id = await one_more(client, biz)
    model = FakeBuilder(fail=True)
    await run(fake_redis, model)
    done = (await client.get(f"/console/jobs/{job_id}", headers=biz.headers())).json()
    assert done["status"] == "failed" and done["error_code"] == "builder_unavailable"
    assert len(model.calls) == 4  # la primera y tres reintentos (60.3)
    assert {r.id for r in await faq_rows(db_session, biz)} == before


async def test_without_a_body_it_is_the_whole_pass_and_other_keys_are_refused(
    client: Any, db_session: AsyncSession, biz: Biz, fake_redis: Any
) -> None:
    await settle(fake_redis)
    refused = await client.post(
        f"{biz.url}/builder",
        json={"only": "faq", "tenant_id": str(uuid.uuid4())},
        headers=biz.headers(),
    )
    assert refused.status_code == 422
    other = await client.post(
        f"{biz.url}/builder", json={"only": "policies"}, headers=biz.headers()
    )
    assert other.status_code == 422
    resp = await client.post(f"{biz.url}/builder", headers=biz.headers())
    assert resp.status_code == 202
    job = next(j for j in await builder_jobs(db_session, biz) if str(j.id) == resp.json()["job_id"])
    assert "only" not in ((job.progress or {}).get("input") or {})
