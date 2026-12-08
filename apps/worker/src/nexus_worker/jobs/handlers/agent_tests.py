"""``tests`` — la suite de un agente (spec 047, T086; requisitos 21.3 a 21.8).

Corre cada prueba **3 veces** contra el mundo simulado (``nexus_worker.simulation``),
con el mismo grafo que el canal y la versión que se prueba (el borrador o la
activa). Cada pasada, con la agenda simulada sembrada de nuevo (61.7):

1. **una conversación** con un cliente simulado que sigue la persona y el plan de
   la prueba (``simulation/customer.py``, spec 047, enmienda del 2026-10-29,
   requisito 61): para al cumplir el plan, al despedirse, al pasar a una persona o
   a los 8 turnos del cliente, y ese tope sin cumplir el plan es un fallo;
2. se comprueba el **estado final**: la cita en la agenda de Reservas, el
   escalado y si se pidió un pago (61.4);
3. si hay juez, juzga **una dimensión por criterio**, con «No sé». Solo bloquea si
   está calibrado el modelo que hace de juez en el despliegue
   (``testing.judge.judge_calibrated``, spec 059, 5.4). Si es el modelo que
   respondió, no cuenta; si es de su familia, se avisa (61.5).

La conversación y por qué terminó se guardan en el resultado de la pasada
(``transcript`` y ``stop``) para «Por qué falló» (61.6). El cliente simulado y el
juez usan los modelos de la plataforma (``platform_models.py``).

**Si un modelo no responde** (el del agente, el del cliente simulado o el del juez
que decide), la pasada no dice nada del agente: queda sin decidir, con ``stop =
model_failed``. Si ninguna se pudo probar, la pasada queda ``failed`` con ``stopped =
model_unavailable`` y el trabajo falla con ese código.

**Ninguna pasada sobrevive a su trabajo.** Si una lanza, las demás se cancelan antes
de que el trabajo quede ``failed``: si siguieran, llamarían al modelo a la vez que el
«Reintentar» que la consola ofrece al ver el fallo.

Las pruebas corren en paralelo dentro del lote del cliente, nunca mezcladas con
otro cliente (garantía 7). Se mide en «Construcción y pruebas» (``source=tests``)
o fuera de las partidas si la paga Auphere (``certification``).

**Con tope** (spec 047, T217): «Construcción y pruebas» la paga Auphere hasta el
tope del partner. Antes de empezar cada prueba se vuelve a mirar la partida
(``build_budget.require_room_for_partner``); agotada, las que faltan no empiezan,
la empezada termina sus tres pasadas, la pasada queda ``failed`` con
``stopped = build_budget_exhausted`` y cuántas no empezaron, y el trabajo falla
con ese código. Cada pasada publica su consumo al terminar (un turno de uso por
pasada), así que la partida ve lo gastado por las anteriores.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
import structlog
from nexus_api.core.tenant_context import tenant_scoped_session
from nexus_api.db.base import get_sessionmaker
from nexus_api.db.models.agent_spec import AgentTest, AgentTestRun
from nexus_api.services.testing import judge as judge_service
from nexus_api.services.testing import runs as runs_service
from nexus_api.services.testing.suites import ensure_suite, list_tests

from nexus_worker.jobs.registry import (
    JobContext,
    JobFailed,
    JobHandler,
    JobOutcome,
    JobRegistry,
    default_registry,
)
from nexus_worker.metering.collector import usage_turn
from nexus_worker.simulation.customer import (
    MAX_CUSTOMER_TURNS,
    MODEL_FAILED,
    Conversation,
    Customer,
    converse,
    judge_warnings,
    other_model,
)
from nexus_worker.simulation.failures import failure_of_call, note_model_failure
from nexus_worker.simulation.runner import (
    close_conversation,
    default_router,
    open_conversation,
    run_turn,
)
from nexus_worker.simulation.world import World, seed_world

log = structlog.get_logger(__name__)

KIND = "tests"
TIMEOUT_S = 600.0
#: El estado honesto de una suite que se paró sin partida (T217).
BUDGET_EXHAUSTED = "build_budget_exhausted"
#: Requisito 68.6: una pasada a cargo de la bolsa no la deja sin saldo.
CLIENT_BAG_LOW = "client_bag_low"
#: Y el de una en la que ningún modelo respondió: no se ha probado nada.
MODEL_UNAVAILABLE = "model_unavailable"
#: Spec 086 (CSO-1, 8.2; garantía 7): la versión de la pasada no es del agente que se
#: prueba (o no se ve desde este negocio). No corre: contestaría el otro agente.
VERSION_OF_ANOTHER_AGENT = "version_of_another_agent"
#: Cuántas pasadas a la vez dentro del lote del cliente.
PARALLEL = 4

#: ``model``: solo cuando el configurado es el que respondió (:func:`_judge_for`).
Judge = Callable[..., Awaitable[str]]
JudgeFactory = Callable[[uuid.UUID], Judge | None]
CustomerFactory = Callable[[uuid.UUID], Customer | None]


def judge_model() -> str:
    """El de la plataforma (requisito 64.2): ``NEXUS_LLM_JUDGE_MODEL`` o el de simular.
    Es el mismo que el registro publica como ``default_models()["judge"]`` (spec 059)."""
    from nexus_worker.platform_models import platform_model

    return platform_model("judge")


def _judge_for(configured: str | None, responding: Sequence[str]) -> str | None:
    """El juez de esta conversación: el configurado o, si ese respondió en ella, el
    primer modelo de la plataforma que no lo hizo (61.5). Saltarse el juez dejaría la
    prueba en «No sé» pagando la conversación. Sin salida, el configurado (y se avisa)."""
    if configured is None or configured not in set(responding):
        return configured
    from nexus_worker.config import get_worker_settings

    settings = get_worker_settings()
    others = (
        settings.llm_simulation_model,
        # Antes el de responder: el clasificador es para clasificar, no para juzgar.
        settings.llm_respond_model,
        settings.llm_classify_model,
    )
    return next((m for m in others if m and m not in set(responding)), configured)


def default_judge(tenant_id: uuid.UUID) -> Judge | None:
    """El juez, de otra familia que el agente; sin él en local (en memoria)."""
    from nexus_worker.config import get_worker_settings
    from nexus_worker.runtime.llm import LiteLLMProvider

    settings = get_worker_settings()
    if settings.llm_use_inmemory:
        return None
    provider = LiteLLMProvider(context_management=None)
    configured = judge_model()

    async def judge(messages: list[dict[str, str]], *, model: str | None = None) -> str:
        return await provider.acomplete(
            tenant_id=tenant_id, role="judge", model=model or configured, messages=messages
        )

    return judge


TURN_LIMIT_WHY = (
    f"La conversación llegó a {MAX_CUSTOMER_TURNS} turnos del cliente sin cumplir su plan."
)


async def _attempt(
    *,
    ctx: JobContext,
    run: AgentTestRun,
    test: AgentTest,
    attempt: int,
    judge: Judge | None,
    judge_blocks: bool,
    router: Any,
    customer: Customer | None = None,
    judge_name: str | None = None,
    warnings: set[str] | None = None,
    reference: str | None = None,
    version_prompt: str | None = None,
) -> bool | None:
    sm = get_sessionmaker()
    # 61.7: cada pasada empieza con la agenda simulada sembrada de nuevo.
    async with sm() as session, tenant_scoped_session(session, ctx.tenant_id):
        world = await seed_world(session, run.agent_id)
    conv = await open_conversation(ctx.tenant_id)
    assert run.agent_config_id is not None
    version_id = run.agent_config_id

    async def agent_turn(text: str) -> Any:
        return await run_turn(
            tenant_id=ctx.tenant_id,
            version_id=version_id,
            world=world,
            conv=conv,
            text=text,
            llm_router=router,
            # Spec 086 (8.2): second lock, in case the version changed under the run.
            agent_id=run.agent_id,
            model_policy=run.model_policy if run.reason == "certification" else None,
            # Spec 057 (requisito 4, decisión 1): las pruebas miden el texto del
            # agente con la agenda simulada lista. Con la del cliente, uno sin
            # profesionales suspendería las de reservar y bloquearía publicar.
            agenda_ready=True,
        )

    talk = Conversation(
        transcript=[
            {"role": "customer", "text": test.first_message, "bubbles": [test.first_message]}
        ]
    )
    try:
        talk = await converse(
            first_message=test.first_message,
            persona=test.persona,
            plan=test.plan,
            customer=customer,
            agent_turn=agent_turn,
            world=world,
        )
    except Exception as exc:  # una pasada que revienta falla, con su motivo
        log.warning(
            "jobs.tests.attempt_failed", test_id=str(test.id), error_kind=type(exc).__name__
        )
        passed: bool | None = False
        explanation: str | None = f"El agente no terminó el turno ({type(exc).__name__})."
        state = world.final_state()
        dims: list[dict[str, Any]] = []
    else:
        state = world.final_state()
        passed, explanation, dims = await _decide(
            ctx=ctx,
            test=test,
            talk=talk,
            world=world,
            state=state,
            judge=judge,
            judge_blocks=judge_blocks,
            judge_name=judge_name,
            warnings=warnings,
            reference=reference,
            agent_id=run.agent_id,
            version_prompt=version_prompt,
        )
    finally:
        await close_conversation(ctx.tenant_id, conv)
    await _record(ctx, run, test, attempt, passed, dims, explanation, state, talk)
    return passed


async def _decide(
    *,
    ctx: JobContext,
    test: AgentTest,
    talk: Conversation,
    world: World,
    state: dict[str, Any],
    judge: Judge | None,
    judge_blocks: bool,
    judge_name: str | None,
    warnings: set[str] | None,
    reference: str | None = None,
    agent_id: uuid.UUID | None = None,
    version_prompt: str | None = None,
) -> tuple[bool | None, str | None, list[dict[str, Any]]]:
    """Lo que dice una pasada de la conversación que tuvo: si pasó, por qué no y lo
    que vio el juez. Sin modelo no dice nada (``stop = model_failed``)."""
    if talk.failure is not None:
        if talk.failure.who != "agent":  # el del agente ya lo apuntó ``run_turn``
            await note_model_failure(ctx.tenant_id, talk.failure)
        return None, talk.failure.why, []
    state_ok, checked = judge_service.check_state(test.expected_state or {}, state)
    chosen = _judge_for(judge_name, talk.responding)
    said = judge_warnings(judge_model=chosen, responding=talk.responding)
    if warnings is not None:
        warnings.update(said)
    verdict: judge_service.JudgeResult | None = None
    judge_down: Exception | None = None
    # 61.5: el juez no es el modelo que respondió; si lo es, su veredicto no cuenta.
    if judge is not None and test.criteria and "judge_same_model" not in said:
        knowledge = await _knowledge_of(ctx.tenant_id, agent_id, talk.transcript)
        messages = judge_service.judge_messages(
            criteria=test.criteria,
            transcript=talk.transcript,
            actions=[a.phrase for a in world.actions],
            reference=reference,
            agent=judge_service.agent_reference(version_prompt, knowledge),
        )
        try:
            raw = await (judge(messages) if chosen == judge_name else judge(messages, model=chosen))
        except Exception as exc:
            judge_down = exc
        else:
            verdict = judge_service.parse_judge(raw, test.criteria)
    passed = judge_service.attempt_passed(state_ok, verdict, judge_blocks=judge_blocks)
    needed_the_judge = passed is None or (passed and judge_blocks)
    if judge_down is not None and needed_the_judge and talk.stop != "turn_limit":
        # Un estado en rojo o el tope de turnos deciden sin juez. Esto no.
        talk.stop = MODEL_FAILED
        talk.failure = failure_of_call("judge", judge_down)
        await note_model_failure(ctx.tenant_id, talk.failure)
        return None, talk.failure.why, []
    dims = [d.to_json() for d in verdict.dimensions] if verdict else []
    reasons = [c for c in checked if not c.endswith(": ok")]
    if verdict is not None:
        reasons += [f"{d.key}: {d.why}" for d in verdict.dimensions if d.verdict == "fail"]
    explanation = "Se comprobó: " + "; ".join(reasons) if passed is False and reasons else None
    if passed is None and reasons:
        # Sin calibrar, el juez no tumba la pasada; lo que vio se dice igual (66.6).
        explanation = "El juez no lo dio por bueno: " + "; ".join(reasons)
    if talk.stop == "turn_limit":
        # 61.3: el tope sin cumplir el plan es un fallo, con ese motivo.
        passed = False
        explanation = TURN_LIMIT_WHY + (f" {explanation}" if explanation else "")
    return passed, explanation, dims


async def _record(
    ctx: JobContext,
    run: AgentTestRun,
    test: AgentTest,
    attempt: int,
    passed: bool | None,
    dims: list[dict[str, Any]],
    explanation: str | None,
    state: dict[str, Any],
    talk: Conversation,
) -> None:
    async with get_sessionmaker()() as session, tenant_scoped_session(session, ctx.tenant_id):
        await runs_service.record_attempt(
            session,
            run=run,
            test=test,
            attempt=attempt,
            passed=passed,
            dimensions=dims,
            explanation=explanation,
            final_state=state,
            transcript=talk.transcript,
            stop=talk.stop,
        )


async def _all_or_none(passes: list[Coroutine[Any, Any, None]]) -> None:
    """Corre las pasadas; si una lanza, cancela las demás y espera a que acaben antes
    de propagarlo. ``gather`` solo no las cancela: seguirían llamando al modelo con el
    trabajo ya ``failed`` (staging, 2026-10-30 y 2026-11-03)."""
    tasks = [asyncio.create_task(p) for p in passes]
    try:
        await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


async def _close_unfinished(tenant_id: uuid.UUID, run_id: uuid.UUID, exc: BaseException) -> None:
    """Una pasada que no termina se cierra: la fila no se queda ``running`` para
    siempre. Nunca tapa el error que la trajo aquí."""
    stopped = "internal" if isinstance(exc, Exception) else "interrupted"
    try:
        async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
            run = await session.get(AgentTestRun, run_id)
            if run is not None:
                run.status = "failed"
                run.summary = {**(run.summary or {}), "stopped": stopped}
                run.finished_at = datetime.now(UTC)
    except Exception as closing:
        log.warning(
            "jobs.tests.close_failed", run_id=str(run_id), error_kind=type(closing).__name__
        )


async def _partner_of(tenant_id: uuid.UUID) -> uuid.UUID | None:
    from nexus_api.db.models import Tenant

    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        partner_id: uuid.UUID | None = await session.scalar(
            sa.select(Tenant.partner_id).where(Tenant.id == tenant_id)
        )
    return partner_id


async def _has_room(partner_id: uuid.UUID) -> bool:
    """¿Le queda «Construcción y pruebas» al partner? (T217)."""
    from nexus_api.services.wallet import build_budget
    from nexus_api.services.wallet.bags import WalletError

    try:
        await build_budget.require_room_for_partner(partner_id)
    except WalletError:
        return False
    return True


async def _bag_has_room(partner_id: uuid.UUID, tenant_id: uuid.UUID, agent_id: uuid.UUID) -> bool:
    """¿Queda en la bolsa para otra prueba, sin dejar sin saldo a quien atiende? (68.6)"""
    from nexus_api.services.testing.billing import bag_keeps_room

    async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
        kept: bool = await bag_keeps_room(
            session, partner_id=partner_id, tenant_id=tenant_id, agent_id=agent_id
        )
    return kept


async def _business_data(tenant_id: uuid.UUID, agent_id: uuid.UUID) -> str | None:
    """Los datos del negocio para que el juez compare (66.9), los mismos que lee el agente.
    Si no se pueden leer, juzga sin ellos: dirá «No sé», que es lo que sabe."""
    from nexus_api.db.models import Agent
    from nexus_api.services.business.compilation import load_facts, render_facts

    try:
        async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
            agent = await session.get(Agent, agent_id)
            return render_facts(await load_facts(session, agent)) if agent is not None else None
    except Exception as exc:
        log.warning(
            "tests.business_data_failed", tenant_id=str(tenant_id), error_kind=type(exc).__name__
        )
        return None


async def _version_prompt(
    tenant_id: uuid.UUID, agent_id: uuid.UUID, version_id: uuid.UUID | None
) -> str | None:
    """Lo que el agente lee de verdad en las pruebas: el prompt de la versión probada
    (``simulation.runner`` lo carga con ``bundle_of``), con sus instrucciones y «Lo que
    sabes como este agente». Bug «el juez solo mira la ficha».

    Spec 086 (CSO-1, 8.2; garantía 7): solo si la versión es del agente que se prueba.
    La RLS la deja dentro del negocio, no dentro del agente; una versión de otro
    agente no le da su prompt al juez, que evalúa sin él."""
    from nexus_api.db.models import AgentConfig

    if version_id is None:
        return None
    try:
        async with get_sessionmaker()() as session, tenant_scoped_session(session, tenant_id):
            prompt: str | None = await session.scalar(
                sa.select(AgentConfig.system_prompt_rendered).where(
                    AgentConfig.id == version_id, AgentConfig.agent_id == agent_id
                )
            )
        return prompt
    except Exception as exc:
        log.warning(
            "tests.version_prompt_failed", tenant_id=str(tenant_id), error_kind=type(exc).__name__
        )
        return None


async def _knowledge_of(
    tenant_id: uuid.UUID, agent_id: uuid.UUID | None, transcript: Sequence[Any]
) -> list[str]:
    """El conocimiento que recibió el agente en la conversación: el de cada mensaje del
    cliente simulado, leído como lo lee el turno (``load_knowledge_for_turn``, con el
    mensaje como consulta). Si no se puede leer, el juez sigue sin él."""
    from nexus_worker.runtime.console_context import load_knowledge_for_turn

    blocks: list[str] = []
    for turn in transcript:
        if not isinstance(turn, dict) or turn.get("role") != "customer":
            continue
        query = str(turn.get("text") or " ".join(str(b) for b in turn.get("bubbles") or []))
        try:
            block, _sources = await load_knowledge_for_turn(tenant_id, agent_id, query)
        except Exception as exc:
            log.warning(
                "tests.knowledge_failed", tenant_id=str(tenant_id), error_kind=type(exc).__name__
            )
            return blocks
        if block and block not in blocks:
            blocks.append(block)
    return blocks


async def run_suite(
    ctx: JobContext,
    run_id: uuid.UUID,
    *,
    judge: Judge | None,
    router: Any,
    customer: Customer | None = None,
) -> dict[str, Any]:
    """Corre la pasada ``run_id`` entera y devuelve su resumen. La usan el
    trabajo ``tests`` y el de publicar (que prueba el borrador antes de decidir).

    Spec 086 (CSO-1, 8.2; garantía 7): la versión que corre es la de
    ``run.agent_config_id``, y la RLS la deja dentro del negocio, no dentro del
    agente. Si no es del agente que se prueba, la pasada no corre: queda ``failed``
    con ``stopped = version_of_another_agent``, sin llamar a ningún modelo ni al juez,
    y el trabajo falla con ese código. Hoy nadie la crea así (``create_run`` toma
    ``target_version(agent_id)``): es defensa en profundidad."""
    from nexus_api.db.models import AgentConfig

    sm = get_sessionmaker()
    refused: tuple[uuid.UUID, uuid.UUID] | None = None
    async with sm() as session, tenant_scoped_session(session, ctx.tenant_id):
        run = await session.get(AgentTestRun, run_id)
        if run is None or run.agent_config_id is None:
            raise JobFailed("no_version")
        version_agent = await session.scalar(
            sa.select(AgentConfig.agent_id).where(AgentConfig.id == run.agent_config_id)
        )
        if version_agent != run.agent_id:
            # Written here and raised after the block: a raise inside rolls it back.
            refused = (run.agent_id, run.agent_config_id)
            run.status = "failed"
            run.summary = {**(run.summary or {}), "stopped": VERSION_OF_ANOTHER_AGENT}
            run.finished_at = datetime.now(UTC)
        else:
            run.status = "running"
            suite = await ensure_suite(session, run.agent_id)
            scope_test = None
            if run.scope == "one":
                scope_test = uuid.UUID(str((run.summary or {}).get("test_id")))
            tests = await runs_service.tests_of_run(
                session,
                run.agent_id,
                await list_tests(session, suite),
                scope=run.scope,
                test_id=scope_test,
            )
            # Spec 059 (5.4): solo bloquea si está calibrado el juez del registro, no
            # cualquier modelo calibrado como juez.
            judge_blocks = await judge_service.judge_calibrated(session, model=judge_model())
            session.expunge_all()
    if refused is not None:
        log.warning(
            "suite.refused",
            tenant_id=str(ctx.tenant_id),
            agent_id=str(refused[0]),
            run_id=str(run_id),
            version_id=str(refused[1]),
            reason=VERSION_OF_ANOTHER_AGENT,
        )
        raise JobFailed(VERSION_OF_ANOTHER_AGENT)
    on_the_bag = run.paid_by == "client_bag"
    paid = run.paid_by == "partner" or on_the_bag
    source = "tests_client" if on_the_bag else ("tests" if paid else "certification")
    partner_id = await _partner_of(ctx.tenant_id) if paid else None
    out_of_money = CLIENT_BAG_LOW if on_the_bag else BUDGET_EXHAUSTED
    gate = asyncio.Semaphore(PARALLEL)
    warnings: set[str] = set()
    judge_name = judge_model() if judge is not None else None
    reference = await _business_data(ctx.tenant_id, run.agent_id) if judge is not None else None
    version_prompt = (
        await _version_prompt(ctx.tenant_id, run.agent_id, run.agent_config_id)
        if judge is not None
        else None
    )
    # T217: whether each test may start, decided once (at its first pass to get
    # the gate) and in order; once the budget runs out, no other test starts.
    decisions: dict[uuid.UUID, bool] = {}
    deciding = asyncio.Lock()

    async def may_start(test: AgentTest) -> bool:
        if partner_id is None:
            return True
        async with deciding:
            if test.id not in decisions:
                stopped = any(not ok for ok in decisions.values())
                decisions[test.id] = not stopped and (
                    await _bag_has_room(partner_id, ctx.tenant_id, run.agent_id)
                    if on_the_bag
                    else await _has_room(partner_id)
                )
            return decisions[test.id]

    async def one(test: AgentTest, attempt: int) -> None:
        async with gate:
            if not await may_start(test):
                return
            # One usage turn per pass: what it spent reaches the budget before the
            # next test is decided (T217).
            async with usage_turn(
                tenant_id=ctx.tenant_id,
                turn_id=f"job:{ctx.job_id}:{test.id}:{attempt}",
                source=source,
                agent_id=run.agent_id,
            ):
                await _attempt(
                    ctx=ctx,
                    run=run,
                    test=test,
                    attempt=attempt,
                    judge=judge,
                    judge_blocks=judge_blocks,
                    router=router,
                    customer=customer,
                    judge_name=judge_name,
                    warnings=warnings,
                    reference=reference,
                    version_prompt=version_prompt,
                )
            await ctx.progress(
                step="running", block={"key": f"{test.id}:{attempt}", "test_id": str(test.id)}
            )

    try:
        await _all_or_none([one(t, n) for t in tests for n in range(1, runs_service.RUNS + 1)])
    except BaseException as exc:
        await _close_unfinished(ctx.tenant_id, run_id, exc)
        raise
    not_started = sum(1 for t in tests if decisions.get(t.id) is False)
    stopped: str | None = None
    async with sm() as session, tenant_scoped_session(session, ctx.tenant_id):
        fresh = await session.get(AgentTestRun, run.id)
        assert fresh is not None
        live = [
            await session.get(AgentTest, t.id) for t in tests if decisions.get(t.id) is not False
        ]
        summary = await runs_service.finish_run(
            session, fresh, ran=[t for t in live if t is not None]
        )
        if not_started:
            # T217: an honest state — what did not start, and why.
            summary = {**summary, "stopped": out_of_money, "not_started": not_started}
            fresh.summary = {
                **(fresh.summary or {}),
                "stopped": out_of_money,
                "not_started": not_started,
            }
            fresh.status = "failed"
            stopped = out_of_money
        elif await runs_service.nothing_tested(session, fresh):
            # Ni un 0 de 17 ni «Pruebas terminadas»: no se ha probado nada.
            summary = {**summary, "stopped": MODEL_UNAVAILABLE}
            fresh.summary = {**(fresh.summary or {}), "stopped": MODEL_UNAVAILABLE}
            fresh.status = "failed"
            stopped = MODEL_UNAVAILABLE
        elif fresh.reason == "certification":
            # Spec 047 (39.9): la comprobación de calidad decide y, si pasa,
            # certifica para el agente los modelos con los que conversaría.
            from nexus_api.services.agent_quality import finish_check

            summary = {**summary, "quality_check": await finish_check(session, fresh, summary)}
        if warnings:
            # 61.5: se avisa al operador (en el resumen de la pasada y en el log).
            summary = {**summary, "warnings": sorted(warnings)}
            fresh.summary = {**(fresh.summary or {}), "warnings": sorted(warnings)}
            log.warning(
                "tests.judge_warning",
                tenant_id=str(ctx.tenant_id),
                agent_id=str(run.agent_id),
                run_id=str(run.id),
                judge_model=judge_name,
                warnings=sorted(warnings),
            )
        reason, sections = fresh.reason, list((fresh.summary or {}).get("sections", []))
    if stopped is not None:
        log.warning(
            "suite.stopped",
            tenant_id=str(ctx.tenant_id),
            agent_id=str(run.agent_id),
            run_id=str(run.id),
            reason=stopped,
            not_started=not_started,
            model_failed=summary.get("model_failed"),
        )
        raise JobFailed(stopped)
    await tell_failing(
        ctx.tenant_id, run.agent_id, reason=reason, failed=summary.get("failed"), sections=sections
    )
    log.info(
        "suite.run",
        tenant_id=str(ctx.tenant_id),
        agent_id=str(run.agent_id),
        run_id=str(run.id),
        version_id=str(run.agent_config_id) if run.agent_config_id else None,
        passed=summary.get("passed"),
        failed=summary.get("failed"),
        flaky=summary.get("flaky"),
        model_failed=summary.get("model_failed"),
    )
    return dict(summary)


async def tell_failing(
    tenant_id: uuid.UUID,
    agent_id: uuid.UUID,
    *,
    reason: str | None,
    failed: Any,
    sections: list[str],
) -> None:
    """Requisito 13.7: la pasada en segundo plano que lanzó un cambio de la ficha
    deja pruebas en rojo → ``agent.tests.failing`` al partner, una por agente y
    día (``events.md`` §3). Las demás pasadas las lanzó alguien que ya mira."""
    if reason != "business_change" or not failed:
        return
    from nexus_api.services.channel_config import announce

    await announce(
        tenant_id=tenant_id,
        kind="agent.tests.failing",
        severity="warning",
        data={"agent_id": str(agent_id), "failed": int(failed), "sections": sections},
        dedupe_key=f"agent.tests.failing:{agent_id}:{datetime.now(UTC).date().isoformat()}",
    )


def customer_model() -> str:
    """El del cliente simulado (requisito 64.2): ``NEXUS_LLM_CUSTOMER_SIM_MODEL`` o el
    de clasificar."""
    from nexus_worker.platform_models import platform_model

    return platform_model("customer_sim")


def default_customer(tenant_id: uuid.UUID) -> Customer | None:
    """El cliente simulado de verdad; sin él en local (en memoria): una pasada es
    entonces un solo turno, como antes de la enmienda."""
    from nexus_worker.config import get_worker_settings
    from nexus_worker.runtime.llm import LiteLLMProvider

    settings = get_worker_settings()
    if settings.llm_use_inmemory:
        return None
    provider = LiteLLMProvider(context_management=None)
    model = customer_model()
    alternatives = [judge_model(), settings.llm_respond_model, settings.llm_classify_model]

    async def customer(messages: list[dict[str, str]], *, avoid_model: str | None = None) -> str:
        chosen = other_model(model, avoid=avoid_model, alternatives=alternatives)
        return await provider.acomplete(
            tenant_id=tenant_id, role="customer_sim", model=chosen, messages=messages
        )

    return customer


def make_agent_tests_handler(
    *,
    judge_factory: JudgeFactory | None = None,
    router_factory: Callable[[], Any] | None = None,
    customer_factory: CustomerFactory | None = None,
) -> JobHandler:
    make_judge = judge_factory or default_judge
    make_router = router_factory or default_router
    make_customer = customer_factory or default_customer

    async def handle(ctx: JobContext) -> JobOutcome:
        sm = get_sessionmaker()
        async with sm() as session, tenant_scoped_session(session, ctx.tenant_id):
            run_id = await session.scalar(
                sa.select(AgentTestRun.id).where(
                    AgentTestRun.tenant_id == ctx.tenant_id, AgentTestRun.job_id == ctx.job_id
                )
            )
        if run_id is None:
            raise JobFailed("no_version")
        summary = await run_suite(
            ctx,
            run_id,
            judge=make_judge(ctx.tenant_id),
            router=make_router(),
            customer=make_customer(ctx.tenant_id),
        )
        return JobOutcome(result={"run_id": str(run_id), "summary": summary})

    return handle


def register(registry: JobRegistry = default_registry) -> None:
    if registry.get(KIND) is None:
        registry.register(KIND, make_agent_tests_handler(), timeout_s=TIMEOUT_S)


register()


__all__ = [
    "BUDGET_EXHAUSTED",
    "KIND",
    "MODEL_UNAVAILABLE",
    "PARALLEL",
    "VERSION_OF_ANOTHER_AGENT",
    "customer_model",
    "default_customer",
    "default_judge",
    "make_agent_tests_handler",
    "register",
    "run_suite",
    "tell_failing",
]
