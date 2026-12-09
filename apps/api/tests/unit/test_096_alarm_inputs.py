"""Las alarmas de prod leen tres eventos por su nombre (spec 096, criterio 9.1).

``infra/terraform`` tiene filtros de métricas de CloudWatch que cuentan las
líneas de ``ops.meta_reconciliation``, ``platform_alert`` y
``leader.term_failed``. Si alguno cambia de nombre o deja de emitirse como
literal, la alarma se queda muda sin que nada falle. Esta prueba está en verde
antes de la spec 096 y tiene que seguir en verde después: los eventos de
cierre (``cron.run_complete``) no sustituyen a estos.

Lo del texto de asyncpg que busca el filtro de contraseñas está en
``test_log_pipeline.py``.
"""

from __future__ import annotations

from tests.isolation._event_sweep import sweep

ALARM_EVENTS = frozenset({"ops.meta_reconciliation", "platform_alert", "leader.term_failed"})


def test_the_alarm_events_are_still_emitted_by_name() -> None:
    emissions, stray = sweep(set(ALARM_EVENTS))
    seen = {e.event for e in emissions}
    missing = sorted(ALARM_EVENTS - seen)
    assert not missing, f"eventos que leen las alarmas y ya nadie emite por su nombre: {missing}"
    assert not stray, f"el nombre aparece fuera de una emisión legible: {stray}"
