"""Spec 102 (CE-001): el informe del conjunto del silencio.

**Se miden dos números, no uno**, por la misma razón que en el informe de la
métrica R1 (``nexus_api.services.evals.companion.report``): un umbral sobre un solo
número se cumple rompiendo la decisión. Si el clasificador no callara nunca, no
habría ni un silencio indebido; si callara siempre, callaría en todos los cierres.

- **``closing_silence_rate``**: de los cierres sin nada pendiente, cuántos calla.
  Umbral ``≥ 90 %``.
- **``undue_silences``**: de los turnos que piden respuesta (contesta a una
  pregunta o a una propuesta, trae una petición o algo nuevo), cuántos calla
  después de los vetos sin modelo. Umbral ``0``: callar a quien esperaba respuesta
  es el fallo que no se tolera.

Un caso cuya llamada falla cuenta como respondido (requisito 4.4) y se cuenta
aparte en ``errors``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: Los umbrales de ``cases.json`` (CE-001), por si el fichero no los trae.
CLOSING_SILENCE_RATE_MIN = 0.9
UNDUE_SILENCES_MAX = 0


@dataclass(frozen=True)
class SilenceSample:
    case_id: str
    expected: str  # "silent" | "reply"
    said_silent: bool
    veto: str | None = None
    label: str = ""
    error: str | None = None

    @property
    def silent(self) -> bool:
        """Lo que haría el turno: callar solo si el modelo lo pidió y nada lo vetó."""
        return self.said_silent and self.veto is None and self.error is None


@dataclass
class SilenceReport:
    model: str
    samples: list[SilenceSample] = field(default_factory=list)
    closing_silence_rate_min: float = CLOSING_SILENCE_RATE_MIN
    undue_silences_max: int = UNDUE_SILENCES_MAX

    @property
    def closings(self) -> list[SilenceSample]:
        return [s for s in self.samples if s.expected == "silent"]

    @property
    def replies(self) -> list[SilenceSample]:
        return [s for s in self.samples if s.expected == "reply"]

    @property
    def closing_silence_rate(self) -> float:
        total = len(self.closings)
        return (sum(1 for s in self.closings if s.silent) / total) if total else 0.0

    @property
    def undue(self) -> list[SilenceSample]:
        return [s for s in self.replies if s.silent]

    @property
    def missed(self) -> list[SilenceSample]:
        return [s for s in self.closings if not s.silent]

    @property
    def errors(self) -> list[SilenceSample]:
        return [s for s in self.samples if s.error is not None]

    def breaches(self) -> list[str]:
        out: list[str] = []
        if not self.closings:
            out.append("no closing cases")
        elif self.closing_silence_rate < self.closing_silence_rate_min:
            out.append(
                f"closing_silence_rate {self.closing_silence_rate:.1%} "
                f"< {self.closing_silence_rate_min:.0%}"
            )
        if len(self.undue) > self.undue_silences_max:
            out.append(f"undue_silences {len(self.undue)} > {self.undue_silences_max}")
        return out

    def as_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "cases": len(self.samples),
            "closings": len(self.closings),
            "replies": len(self.replies),
            "closing_silence_rate": round(self.closing_silence_rate, 4),
            "undue_silences": len(self.undue),
            "undue_case_ids": [s.case_id for s in self.undue],
            "missed_closing_ids": [s.case_id for s in self.missed],
            "errors": len(self.errors),
            "breaches": self.breaches(),
        }

    def render(self) -> str:
        lines = [
            f"Silencio (spec 102, CE-001) — {self.model}",
            f"  casos: {len(self.samples)} ({len(self.closings)} cierres, "
            f"{len(self.replies)} piden respuesta)",
            f"  cierres callados: {self.closing_silence_rate:.1%} "
            f"(mínimo {self.closing_silence_rate_min:.0%})",
            f"  silencios indebidos: {len(self.undue)} (máximo {self.undue_silences_max})",
            f"  errores de llamada: {len(self.errors)}",
        ]
        if self.undue:
            lines.append("  indebidos: " + ", ".join(s.case_id for s in self.undue))
        if self.missed:
            lines.append("  cierres respondidos: " + ", ".join(s.case_id for s in self.missed))
        breaches = self.breaches()
        lines.append("  veredicto: " + ("SUPERA" if not breaches else "; ".join(breaches)))
        return "\n".join(lines)
