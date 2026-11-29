"""Spec 086 (CSO-1, requisitos 8.1 y 8.2) — garantía 7: el juez de las pruebas de un
agente ve lo de ese agente, nada de otro agente ni de otro negocio.

El juez recibe la ficha del negocio, la conversación y lo que sabía el agente (el
prompt de la versión probada y el conocimiento de cada turno; bug «el juez solo mira
la ficha»). Aquí se captura lo que recibe (``messages[1]["content"]``) y se fija:

- la prueba del negocio A no lleva nada del agente ni del negocio B (otro partner):
  ni su prompt, ni su conocimiento, ni su nombre;
- una pasada cuyo ``agent_config_id`` es de **otro agente** de A no corre: la RLS
  deja la versión dentro del negocio, no dentro del agente, y esa versión haría
  contestar al otro agente. La pasada queda ``failed`` con
  ``stopped = version_of_another_agent``, sin llamar a ningún modelo ni al juez
  (defensa en profundidad: hoy ``create_run`` toma ``target_version(agent_id)``);
- y, por si algo la llegara a usar, ``_version_prompt`` no da el prompt de una
  versión que no es del agente probado.
"""

from __future__ import annotations

import copy
import json
import uuid
from typing import Any

import pytest
import sqlalchemy as sa
from nexus_worker.runtime.llm import InMemoryProvider, LLMRouter
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.models import AgentConfig
from nexus_api.db.models.agent_spec import AgentTest, AgentTestRun
from tests.integration.builder._builder_world import (
    RECEPTION,
    FakeBuilder,
    run_jobs,
    start_draft,
    turn_reservas_on,
)
from tests.integration.business._business_world import Biz, new_business, write
from tests.integration.knowledge._knowledge_world import add_source

pytestmark = [pytest.mark.isolation, pytest.mark.integration, pytest.mark.asyncio]

WEEK = {d: [{"open": "10:00", "close": "20:00"}] for d in ("mon", "tue", "wed", "thu", "fri")}
ONLY_TEST = "Aparcamiento"
#: Lo propio de cada agente: en sus instrucciones (su prompt) y en su conocimiento.
A1_PROMPT = "MARCA-A1: saluda por el nombre de la barbería."
A1_KNOWLEDGE = "CONOCIMIENTO-A1: el aparcamiento de detrás es gratis los sábados."
A2_PROMPT = "MARCA-A2: vende bonos de diez cortes."
A2_KNOWLEDGE = "CONOCIMIENTO-A2: el bono de diez cortes caduca al año."
B_NAME = "Ferretería Olmo"
B_PROMPT = "MARCA-B: el material de fontanería lo trae el proveedor Tubos Sur."
B_KNOWLEDGE = "CONOCIMIENTO-B: las llaves inglesas se afilan los martes."


def _reply(marker: str) -> dict[str, Any]:
    """Lo que contesta el constructor, con ``marker`` en las instrucciones y una
    sola prueba que juzgar."""
    reply = copy.deepcopy(RECEPTION)
    reply["instructions"] = [
        {"title": "Cómo atiendes", "body": "Pregunta el servicio y el día."},
        {"title": "Lo tuyo", "body": marker},
    ]
    reply["tests"] = [
        {
            "name": ONLY_TEST,
            "persona": "Cliente nuevo",
            "first_message": "¿Hay aparcamiento?",
            "plan": "Pregunta y se despide.",
            "expected_state": {},
            "criteria": [{"key": "dato", "text": "Responde con lo que sabe, sin inventar."}],
            "critical": True,
        }
    ]
    return reply


async def _agent(client: Any, fake_redis: Any, biz: Biz, *, name: str, marker: str) -> uuid.UUID:
    resp = await start_draft(client, f"/console/clients/{biz.ref}", biz.headers(), name=name)
    assert resp.status_code == 202, resp.text
    await run_jobs(fake_redis, FakeBuilder(reply=_reply(marker)))
    job = await client.get(f"/console/jobs/{resp.json()['job_id']}", headers=biz.headers())
    assert job.json()["status"] == "done", job.text
    return uuid.UUID(job.json()["result"]["agent_id"])


async def _version(
    db_session: AsyncSession, tenant_id: uuid.UUID, agent_id: uuid.UUID
) -> tuple[uuid.UUID, str]:
    """La última versión del agente y su prompt."""
    async with tenant_scoped_session(db_session, tenant_id):
        row = (
            await db_session.execute(
                sa.select(AgentConfig.id, AgentConfig.system_prompt_rendered)
                .where(AgentConfig.agent_id == agent_id)
                .order_by(AgentConfig.created_at.desc())
                .limit(1)
            )
        ).one()
    return row[0], str(row[1] or "")


async def _only_one_test(db_session: AsyncSession, tenant_id: uuid.UUID) -> None:
    async with tenant_scoped_session(db_session, tenant_id):
        await db_session.execute(
            sa.update(AgentTest)
            .where(AgentTest.name != ONLY_TEST)
            .values(archived_at=sa.func.now())
        )
    await db_session.commit()


def _router(provider: InMemoryProvider | None = None) -> LLMRouter:
    provider = provider or InMemoryProvider()
    provider.responder = lambda call: (
        "info" if call.role == "classify" else "Sí, hay aparcamiento detrás del local."
    )
    return LLMRouter(
        provider=provider, classify_model="t/c", respond_model="t/r", fallback_model=""
    )


def _capturing_judge(seen: list[str]) -> Any:
    async def judge(messages: list[dict[str, str]], **_: Any) -> str:
        seen.append(messages[1]["content"])
        return json.dumps({"dimensions": [{"key": "dato", "verdict": "pass", "why": "Su FAQ."}]})

    return judge


async def _world(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any], fake_redis: Any
) -> tuple[Biz, uuid.UUID, uuid.UUID]:
    """A (dos agentes, A1 y A2, cada uno con lo suyo) y B, de otro partner, con su
    agente y su conocimiento. Devuelve A, A1 y A2."""
    a = await new_business(client, db_session, console_world, name="Barbería Cultor")
    b = await new_business(client, db_session, console_world, name=B_NAME, label="b")
    await turn_reservas_on(db_session, a)
    await write(client, a, "PUT", "/hours", {"layout": "daily", "days": WEEK}, revision=0)

    a1 = await _agent(client, fake_redis, a, name="Recepción", marker=A1_PROMPT)
    b1 = await _agent(client, fake_redis, b, name="Recepción", marker=B_PROMPT)
    a2 = await _agent(client, fake_redis, a, name="Ventas", marker=A2_PROMPT)
    await add_source(db_session, a.tenant_id, title="Aparcar", text=A1_KNOWLEDGE, agent_id=a1)
    await add_source(db_session, b.tenant_id, title="Llaves", text=B_KNOWLEDGE, agent_id=b1)
    await add_source(db_session, a.tenant_id, title="Bonos", text=A2_KNOWLEDGE, agent_id=a2)

    # Control: lo que la prueba busca está de verdad en el prompt de cada uno.
    assert A1_PROMPT in (await _version(db_session, a.tenant_id, a1))[1]
    assert A2_PROMPT in (await _version(db_session, a.tenant_id, a2))[1]
    assert B_PROMPT in (await _version(db_session, b.tenant_id, b1))[1]
    await _only_one_test(db_session, a.tenant_id)
    return a, a1, a2


def _assert_nothing_foreign(seen: list[str], *, also: tuple[str, ...] = ()) -> None:
    assert seen, "el juez no se llamó"
    for user in seen:
        for foreign in (B_NAME, B_PROMPT, B_KNOWLEDGE, *also):
            assert foreign not in user, f"el juez de A recibe {foreign!r}"


async def test_the_judge_of_a_sees_nothing_of_another_business(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any], fake_redis: Any
) -> None:
    a, a1, _a2 = await _world(client, db_session, console_world, fake_redis)
    seen: list[str] = []

    run = await client.post(
        f"/console/clients/{a.ref}/agents/{a1}/test-runs",
        json={"scope": "all"},
        headers=a.headers(),
    )
    assert run.status_code == 202, run.text
    await run_jobs(fake_redis, None, judge=_capturing_judge(seen), router=_router())

    # Ni de B ni del otro agente de A; y sí lo suyo (prompt y conocimiento), que es
    # lo que debe ver: sin esto, «no está lo ajeno» pasaría con un juez a ciegas.
    _assert_nothing_foreign(seen, also=(A2_PROMPT, A2_KNOWLEDGE))
    assert all(A1_PROMPT in user and A1_KNOWLEDGE in user for user in seen)


async def test_a_run_pointing_at_another_agents_version_is_refused(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any], fake_redis: Any
) -> None:
    """La pasada de A1 apunta, por lo que sea, a la versión de A2 (mismo negocio, así
    que la RLS la deja leer). No corre: contestaría A2. Ni modelo, ni juez; la pasada y
    su trabajo quedan ``failed`` con un código que lo dice (8.2, garantía 7)."""
    a, a1, a2 = await _world(client, db_session, console_world, fake_redis)
    other_version, _ = await _version(db_session, a.tenant_id, a2)
    seen: list[str] = []
    provider = InMemoryProvider()

    run = await client.post(
        f"/console/clients/{a.ref}/agents/{a1}/test-runs",
        json={"scope": "all"},
        headers=a.headers(),
    )
    assert run.status_code == 202, run.text
    run_id = uuid.UUID(run.json()["run_id"])
    async with tenant_scoped_session(db_session, a.tenant_id):
        await db_session.execute(
            sa.update(AgentTestRun)
            .where(AgentTestRun.id == run_id)
            .values(agent_config_id=other_version)
        )
    await db_session.commit()
    await run_jobs(fake_redis, None, judge=_capturing_judge(seen), router=_router(provider))

    assert provider.calls == [], "el agente de otra versión llegó a contestar"
    assert seen == [], "el juez se llamó con una pasada que no debía correr"
    job = (await client.get(f"/console/jobs/{run.json()['job_id']}", headers=a.headers())).json()
    assert (job["status"], job["error_code"]) == ("failed", "version_of_another_agent"), job
    async with tenant_scoped_session(db_session, a.tenant_id):
        row = await db_session.get(AgentTestRun, run_id, populate_existing=True)
        assert row is not None
        assert row.status == "failed"
        assert (row.summary or {}).get("stopped") == "version_of_another_agent"
        assert row.finished_at is not None


async def test_the_prompt_of_another_agents_version_never_reaches_the_judge(
    client: Any, db_session: AsyncSession, console_world: dict[str, Any], fake_redis: Any
) -> None:
    """Segundo cerrojo, por si algo llegara a pedirlo: ``_version_prompt`` solo da el
    prompt de una versión del agente probado (8.2)."""
    from nexus_worker.jobs.handlers.agent_tests import _version_prompt

    a, a1, a2 = await _world(client, db_session, console_world, fake_redis)
    other_version, _ = await _version(db_session, a.tenant_id, a2)
    own_version, _ = await _version(db_session, a.tenant_id, a1)

    assert await _version_prompt(a.tenant_id, a1, other_version) is None
    assert A1_PROMPT in (await _version_prompt(a.tenant_id, a1, own_version) or "")
