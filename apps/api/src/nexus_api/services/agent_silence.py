"""El modo de la decisión de callar — spec 102, requisito 4.6 (D4).

Vive en ``platform_settings.agent_silence_mode`` como ``{"mode": "off" | "shadow" |
"on"}``. Es de la plataforma, no de ningún negocio, y lo cambia solo Auphere desde el
panel (``/admin/platform/agent-silence``).

- ``off``: el agente responde como hoy, y el clasificador ni siquiera pide el booleano.
- ``shadow``: se decide y se registra (``turn.silence_decision``), pero el agente
  responde igual. Sirve para medir con tráfico real.
- ``on``: el agente calla ante un cierre.

El worker lo lee con una caché de 300 s en el proceso, como ``sale_policy``. Sin la
clave, o si la base no contesta, el modo es ``off``: ante la duda, responder (4.4).
"""

from __future__ import annotations

import json
import time
from typing import Any, Literal

import sqlalchemy as sa
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from nexus_api.db.base import get_sessionmaker

log = structlog.get_logger(__name__)

SETTING_KEY = "agent_silence_mode"
CACHE_TTL_S = 300

SilenceMode = Literal["off", "shadow", "on"]
MODES: tuple[SilenceMode, ...] = ("off", "shadow", "on")
DEFAULT_MODE: SilenceMode = "off"

_now = time.monotonic
_cache: tuple[float, SilenceMode] | None = None


def invalidate() -> None:
    global _cache
    _cache = None


def _mode_of(raw: Any) -> SilenceMode:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return DEFAULT_MODE
    mode = raw.get("mode") if isinstance(raw, dict) else None
    for known in MODES:
        if mode == known:
            return known
    return DEFAULT_MODE


async def current_mode() -> SilenceMode:
    """El modo vigente, con caché. Nunca falla: lo que no se lee es ``off``."""
    global _cache
    if _cache is not None and _now() - _cache[0] < CACHE_TTL_S:
        return _cache[1]
    try:
        async with get_sessionmaker()() as session:
            raw = await session.scalar(
                sa.text("SELECT value FROM platform_settings WHERE key = :k"), {"k": SETTING_KEY}
            )
    except Exception as exc:
        log.warning("agent_silence.unreadable", error_kind=type(exc).__name__)
        return DEFAULT_MODE
    mode = _mode_of(raw)
    _cache = (_now(), mode)
    return mode


async def read_setting(session: AsyncSession) -> dict[str, Any]:
    """Lo que enseña el panel: el modo, quién lo puso y cuándo."""
    row = (
        await session.execute(
            sa.text("SELECT value, updated_by, updated_at FROM platform_settings WHERE key = :k"),
            {"k": SETTING_KEY},
        )
    ).first()
    if row is None:
        return {"mode": DEFAULT_MODE, "set_by": None, "set_at": None}
    return {"mode": _mode_of(row.value), "set_by": row.updated_by, "set_at": row.updated_at}


async def store_mode(session: AsyncSession, mode: SilenceMode, *, actor: str) -> SilenceMode:
    """Guarda el modo en la transacción de ``session``. Devuelve el anterior."""
    if mode not in MODES:
        raise ValueError(f"unknown silence mode: {mode}")
    before = await session.scalar(
        sa.text("SELECT value FROM platform_settings WHERE key = :k FOR UPDATE"),
        {"k": SETTING_KEY},
    )
    await session.execute(
        sa.text(
            "INSERT INTO platform_settings (key, value, updated_at, updated_by) "
            "VALUES (:k, CAST(:v AS jsonb), now(), :a) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, "
            "updated_at = now(), updated_by = EXCLUDED.updated_by"
        ),
        {"k": SETTING_KEY, "v": json.dumps({"mode": mode}), "a": actor},
    )
    return _mode_of(before) if before is not None else DEFAULT_MODE
