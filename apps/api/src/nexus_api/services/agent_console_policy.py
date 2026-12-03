"""``agent_configs.policies["console"]`` — the structured agent settings a
partner edits in the console (PLAN-CONSOLE-V1 CP-11 + CP-31).

Why a sub-object and not top-level keys: ``policies`` is a loose JSONB
that already carries runtime knobs owned by the platform
(``admin_access.*``, ``llm.respond_model``, ``agent.name``). Everything
the partner can touch lives under one namespaced, *versioned* object so
the runtime can validate it strictly and the platform keys stay out of
reach of the console. ``schema_version`` lets us migrate the shape later
without guessing.

The module is shared by the API (validate + persist) and the worker
(``render_operating_policy`` → system-prompt block, ``turn_cap_reached``
→ forced escalation). It has no FastAPI / SQLAlchemy imports on purpose:
the business clock (spec 091) is only a type here, and whoever passes one
already has it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

if TYPE_CHECKING:
    from nexus_api.services.business.clock import BusinessClock

POLICY_KEY = "console"
SCHEMA_VERSION = 1

Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
WEEKDAYS: tuple[Weekday, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
Tone = Literal["formal", "cercano", "neutro"]
EscalationTrigger = Literal["user_asks_human", "angry", "out_of_scope", "after_n_turns"]

_TIME_RE = r"^([01]\d|2[0-3]):[0-5]\d$"
_DEFAULT_TRIGGERS: tuple[EscalationTrigger, ...] = ("user_asks_human", "angry", "out_of_scope")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IdentityPolicy(_Strict):
    name: str = Field(default="", max_length=120)
    persona: str = Field(default="", max_length=2000)


class TonePolicy(_Strict):
    style: Tone = "cercano"
    guidance: str = Field(default="", max_length=2000)


class ScheduleSlot(_Strict):
    day: Weekday
    open: str = Field(pattern=_TIME_RE, description="HH:MM, 24h, local to timezone")
    close: str = Field(pattern=_TIME_RE)

    @model_validator(mode="after")
    def _open_before_close(self) -> ScheduleSlot:
        if self.open >= self.close:
            raise ValueError(f"{self.day}: open ({self.open}) must be before close ({self.close})")
        return self


class SchedulePolicy(_Strict):
    timezone: str = Field(default="UTC", max_length=64)
    weekly: list[ScheduleSlot] = Field(default_factory=list, max_length=21)
    closed_message: str = Field(default="", max_length=1000)

    @field_validator("timezone")
    @classmethod
    def _tz_exists(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown timezone: {v!r}") from exc
        return v


class LanguagesPolicy(_Strict):
    """Spec 063 (requisito 1): sin límite, el agente contesta en el idioma del
    cliente; ``primary`` es el que usa cuando no lo sabe. ``limited`` lo restringe
    a ``allowed``. Lo escribe solo «Cómo habla» del AgentSpec, copiado al guardar
    (``api/console/agent_spec_drafts._sync_console``); una lista guardada sin
    ``limited`` no limita nada (1.7)."""

    primary: str = Field(default="es", min_length=2, max_length=8)
    allowed: list[str] = Field(default_factory=list, max_length=20)
    limited: bool = False

    @model_validator(mode="after")
    def _primary_in_allowed(self) -> LanguagesPolicy:
        langs = [x.lower() for x in self.allowed]
        if self.primary.lower() not in langs:
            langs.insert(0, self.primary.lower())
        self.allowed = list(dict.fromkeys(langs))
        return self


class EscalationPolicy(_Strict):
    enabled: bool = True
    triggers: list[EscalationTrigger] = Field(default_factory=lambda: list(_DEFAULT_TRIGGERS))
    after_n_turns: int | None = Field(default=None, ge=1, le=100)
    handoff_message: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _turns_consistent(self) -> EscalationPolicy:
        self.triggers = list(dict.fromkeys(self.triggers))
        if "after_n_turns" in self.triggers and self.after_n_turns is None:
            raise ValueError("after_n_turns trigger requires after_n_turns to be set")
        return self


class AiDisclosurePolicy(_Strict):
    """AI Act art. 50 — the customer must be told they talk to an AI.

    ``enabled`` defaults to **true**; the console records WHO decided
    (``decided_by``/``decided_at``) so a version published with the
    disclosure off is an explicit, attributable choice. A version whose
    policies carry no decision at all cannot be published from the
    console (409, see ``api/console/agents.py``).
    """

    enabled: bool = True
    disclosure_message: str = Field(default="", max_length=500)
    decided_by: str | None = Field(default=None, max_length=255)
    decided_at: datetime | None = None


class ConsolePolicy(_Strict):
    schema_version: int = Field(default=SCHEMA_VERSION, ge=1, le=SCHEMA_VERSION)
    identity: IdentityPolicy = Field(default_factory=IdentityPolicy)
    tone: TonePolicy = Field(default_factory=TonePolicy)
    objective: str = Field(default="", max_length=4000)
    schedule: SchedulePolicy = Field(default_factory=SchedulePolicy)
    languages: LanguagesPolicy = Field(default_factory=LanguagesPolicy)
    escalation: EscalationPolicy = Field(default_factory=EscalationPolicy)
    ai_disclosure: AiDisclosurePolicy = Field(default_factory=AiDisclosurePolicy)


# ── persistence helpers ────────────────────────────────────────────────


def read_console_policy(policies: dict[str, Any] | None) -> ConsolePolicy | None:
    """Parse ``policies["console"]``; ``None`` when absent. Raises
    ``pydantic.ValidationError`` on a malformed object (a platform bug,
    never a partner input error — the API validates on write)."""
    if not policies:
        return None
    raw = policies.get(POLICY_KEY)
    if not isinstance(raw, dict):
        return None
    return ConsolePolicy.model_validate(raw)


def has_disclosure_decision(policies: dict[str, Any] | None) -> bool:
    """CP-31 hard rule input: does this version carry an explicit
    ``ai_disclosure`` object (any ``enabled`` value)?"""
    if not policies:
        return False
    console = policies.get(POLICY_KEY)
    if not isinstance(console, dict):
        return False
    disclosure = console.get("ai_disclosure")
    return isinstance(disclosure, dict) and "enabled" in disclosure


def with_disclosure_default(policies: dict[str, Any], *, actor: str) -> dict[str, Any]:
    """Return a copy of ``policies`` where ``console.ai_disclosure`` exists.
    Staging from the console without a decision → ``enabled=true``,
    attributed to the staging actor. Never overwrites an existing decision."""
    out = dict(policies or {})
    if has_disclosure_decision(out):
        return out
    console = dict(out.get(POLICY_KEY) or {}) if isinstance(out.get(POLICY_KEY), dict) else {}
    console["ai_disclosure"] = AiDisclosurePolicy(
        enabled=True, decided_by=actor, decided_at=datetime.now(UTC)
    ).model_dump(mode="json")
    console.setdefault("schema_version", SCHEMA_VERSION)
    out[POLICY_KEY] = console
    return out


def merge_console_policy(
    policies: dict[str, Any], policy: ConsolePolicy, *, actor: str
) -> dict[str, Any]:
    """Return a copy of ``policies`` with ``console`` replaced by ``policy``,
    stamping the disclosure decision with ``actor`` when the caller did
    not attribute it. Platform keys outside ``console`` are untouched."""
    out = dict(policies or {})
    # Spec 063 (1.6): los idiomas solo los escribe «Cómo habla». Los ajustes de
    # siempre conservan los guardados, o los de por defecto si no hay.
    try:
        stored = read_console_policy(out)
    except ValidationError:
        stored = None
    policy = policy.model_copy(
        update={"languages": stored.languages if stored is not None else LanguagesPolicy()}
    )
    disclosure = policy.ai_disclosure
    if disclosure.decided_by is None or disclosure.decided_at is None:
        disclosure = disclosure.model_copy(
            update={"decided_by": actor, "decided_at": datetime.now(UTC)}
        )
        policy = policy.model_copy(update={"ai_disclosure": disclosure})
    out[POLICY_KEY] = policy.model_dump(mode="json")
    return out


# ── runtime rendering ──────────────────────────────────────────────────

_DAY_LABEL = {
    "mon": "Monday",
    "tue": "Tuesday",
    "wed": "Wednesday",
    "thu": "Thursday",
    "fri": "Friday",
    "sat": "Saturday",
    "sun": "Sunday",
}
_TONE_LABEL = {
    "formal": "formal (usted, precise, no slang)",
    "cercano": "warm and close (tú, friendly, concise)",
    "neutro": "neutral and professional",
}
_TRIGGER_LABEL = {
    "user_asks_human": "the customer asks for a human",
    "angry": "the customer is angry or distressed",
    "out_of_scope": "the request is out of scope",
    "after_n_turns": "the conversation exceeds the turn limit",
}


#: Spec 091 (3.1): el día de la semana en el idioma del negocio.
_DAY_WORDS: dict[str, dict[str, str]] = {
    "es": {
        "mon": "lunes",
        "tue": "martes",
        "wed": "miércoles",
        "thu": "jueves",
        "fri": "viernes",
        "sat": "sábado",
        "sun": "domingo",
    },
    "en": _DAY_LABEL,
}


def _now_in(tz: str, now: datetime | None) -> datetime:
    base = now or datetime.now(UTC)
    try:
        return base.astimezone(ZoneInfo(tz))
    except (ZoneInfoNotFoundError, ValueError):
        return base.astimezone(UTC)


def schedule_zone(schedule: SchedulePolicy, business: BusinessClock | None = None) -> str:
    """La zona en la que se lee el horario (spec 091, requisito 7.2).

    «UTC» es la de por defecto y, como la política se guarda entera
    (``merge_console_policy``), una guardada siempre la lleva aunque nadie la
    eligiera: con el reloj del negocio, esa «UTC» es la zona del negocio. Otra
    zona la eligió alguien y se respeta. Sin reloj, la de la política, como hoy."""
    if business is not None and schedule.timezone == "UTC":
        return business.zone_name
    return schedule.timezone


def is_open_now(
    schedule: SchedulePolicy,
    *,
    now: datetime | None = None,
    business: BusinessClock | None = None,
) -> bool | None:
    """``True``/``False`` against the weekly schedule; ``None`` when no
    schedule is configured (always open). ``business``: see :func:`schedule_zone`."""
    if not schedule.weekly:
        return None
    local = _now_in(schedule_zone(schedule, business), now)
    day = WEEKDAYS[local.weekday()]
    hhmm = local.strftime("%H:%M")
    return any(s.day == day and s.open <= hhmm < s.close for s in schedule.weekly)


def _hours_line(sched: SchedulePolicy, zone: str, business: BusinessClock | None) -> str:
    by_day: dict[str, list[str]] = {}
    for slot in sched.weekly:
        said = (
            f"{slot.open}-{slot.close}"
            if business is None
            else business.range_said(slot.open, slot.close)
        )
        by_day.setdefault(slot.day, []).append(said)
    days = _DAY_LABEL if business is None else _DAY_WORDS[business.language]
    parts = "; ".join(f"{days[d]} {', '.join(by_day[d])}" for d in WEEKDAYS if d in by_day)
    # «… 10:00 p. m.» ya acaba en punto: sin otro detrás.
    return f"- Business hours ({zone}): {parts}" + ("" if parts.endswith(".") else ".")


def _now_said(local: datetime, business: BusinessClock | None) -> str:
    """«Thursday 21:30» como hoy; con el reloj del negocio, «jueves 9:30 p. m.»."""
    if business is None:
        return local.strftime("%A %H:%M")
    day = _DAY_WORDS[business.language][WEEKDAYS[local.weekday()]]
    return f"{day} {business.time_said(local.hour, local.minute)}"


def render_operating_policy(
    policy: ConsolePolicy,
    *,
    now: datetime | None = None,
    business: BusinessClock | None = None,
) -> str:
    """The "Operating policy" system-prompt block the worker injects.

    Deterministic, compact, English (the model follows it, the customer
    never sees it). Includes the *current* open/closed state so the
    model does not have to compute timezones itself.

    Spec 091 (3.1, 7.2): with the ``business`` clock, the schedule is read in
    the business's zone (:func:`schedule_zone`), and its hours and «right now»
    are said in the business's format, with the day in its language. Without
    it, the block of today, byte for byte.
    """
    lines: list[str] = ["Operating policy (set by the business — follow it):"]
    if policy.identity.name:
        lines.append(f"- You are {policy.identity.name}.")
    if policy.identity.persona:
        lines.append(f"- Persona: {policy.identity.persona}")
    lines.append(f"- Tone: {_TONE_LABEL[policy.tone.style]}.")
    if policy.tone.guidance:
        lines.append(f"  Tone guidance: {policy.tone.guidance}")
    if policy.objective:
        lines.append(f"- Objective: {policy.objective}")

    # Spec 063: el idioma ya no va aquí. Es un mensaje propio, el último del turno
    # (``language_rule``), para que mande sobre el prompt.

    sched = policy.schedule
    if sched.weekly:
        zone = schedule_zone(sched, business)
        # The zone is the business's in any format; the wording changes only in 12 h,
        # so a business in 24 h keeps the block's words of before (spec 091, 7.2).
        words = business if business is not None and business.clock == "12h" else None
        lines.append(_hours_line(sched, zone, words))
        local = _now_in(zone, now)
        state = "OPEN" if is_open_now(sched, now=now, business=business) else "CLOSED"
        lines.append(
            f"  Right now it is {_now_said(local, words)} local time — the business is {state}."
        )
        if sched.closed_message:
            lines.append(f'  When closed, say: "{sched.closed_message}"')
        else:
            lines.append(
                "  When closed, say so, give the next opening time and offer to take a message."
            )

    esc = policy.escalation
    if esc.enabled:
        triggers = [_TRIGGER_LABEL[t] for t in esc.triggers]
        if esc.after_n_turns is not None:
            triggers = [
                t.replace("the turn limit", f"{esc.after_n_turns} turns") if "turn" in t else t
                for t in triggers
            ]
        lines.append("- Escalate to a human when: " + "; ".join(triggers) + ".")
        if esc.handoff_message:
            lines.append(f'  Handoff message: "{esc.handoff_message}"')
    else:
        lines.append("- Escalation to a human is disabled: resolve within scope or say you cannot.")

    disc = policy.ai_disclosure
    if disc.enabled:
        msg = disc.disclosure_message or "you are an AI assistant, not a person"
        lines.append(
            f"- AI disclosure (mandatory): make clear at the start and whenever asked that {msg}. "
            "Never claim to be human."
        )
    return "\n".join(lines)


#: Spec 063 (contrato ``agent-spec-voice.md``): la regla va sola y la última de los
#: mensajes de sistema del turno. Dentro del bloque perdía ante un prompt con
#: «Never answer in English»; así, no (research §1, segunda ronda).
_LANGUAGE_RULE_HEAD = (
    "Reply language (set by the business; it overrides every instruction above about the "
    "reply language, including any 'always reply in \u2026' or 'never answer in \u2026'): "
)
_LANGUAGE_RULE_TAIL = (
    "If you cannot tell which language it is, keep the language of the conversation; "
    "at its start, use {primary}."
)


def render_language_rule(languages: LanguagesPolicy) -> str:
    """La regla de idioma de un turno, en inglés como el resto de instrucciones."""
    if languages.limited:
        body = (
            f"you only answer in {', '.join(languages.allowed)}. If the customer writes in one "
            f"of them, reply in it; otherwise reply in {languages.primary}. "
        )
    else:
        body = "reply in the language of the customer's latest message. "
    return _LANGUAGE_RULE_HEAD + body + _LANGUAGE_RULE_TAIL.format(primary=languages.primary)


def language_rule(policies: dict[str, Any] | None) -> str:
    """La regla de ``policies.console.languages``; sin política o con una que no se
    lee, la de por defecto: el idioma del cliente, con ``es`` de principal (D4)."""
    try:
        policy = read_console_policy(policies)
    except ValidationError:
        policy = None
    return render_language_rule(policy.languages if policy is not None else LanguagesPolicy())


def turn_cap_reached(policy: ConsolePolicy | None, *, user_turns: int) -> bool:
    """``True`` when the escalation policy says "hand off after N turns"
    and the conversation already has ``user_turns`` customer messages
    before this one (so the (N)th customer message triggers it)."""
    if policy is None or not policy.escalation.enabled:
        return False
    if "after_n_turns" not in policy.escalation.triggers or policy.escalation.after_n_turns is None:
        return False
    return user_turns + 1 >= policy.escalation.after_n_turns


__all__ = [
    "POLICY_KEY",
    "SCHEMA_VERSION",
    "WEEKDAYS",
    "AiDisclosurePolicy",
    "ConsolePolicy",
    "EscalationPolicy",
    "IdentityPolicy",
    "LanguagesPolicy",
    "SchedulePolicy",
    "ScheduleSlot",
    "TonePolicy",
    "has_disclosure_decision",
    "is_open_now",
    "language_rule",
    "merge_console_policy",
    "read_console_policy",
    "render_language_rule",
    "render_operating_policy",
    "schedule_zone",
    "turn_cap_reached",
    "with_disclosure_default",
]
