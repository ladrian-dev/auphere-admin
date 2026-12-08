"""Spec 096 (requisito 7.7, T043): los eventos de cierre cumplen su contrato.

El catálogo se lee de ``specs/096-logs-limpios/contracts/events.md`` (un
apartado ``## N. `evento``` por cada uno, con su tabla de campos) y se barre el
código de producto con el mismo escáner que la garantía 6 de la 047
(``_event_sweep.py``):

- el nombre va literal en la llamada (o en una constante del módulo);
- nada de ``**kwargs`` (un ``**{...}`` literal de claves constantes cuenta
  como sus campos);
- solo campos declarados; donde se declara ``error``, también ``error_kind`` y
  ``error_code``;
- ningún campo de texto libre ni ``result``;
- ``tenant_id`` explícito donde la tabla lo da por «siempre».

Y los eventos que sustituyen ya no se emiten. Los cierres de los crons
(``<cron>.tick``…) los barre T042, no esta prueba.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from ._event_sweep import ROOT, Emission, log_calls, source_files, sweep

CONTRACT = ROOT / "specs" / "096-logs-limpios" / "contracts" / "events.md"

#: Campos que llevan texto libre, teléfonos o el resultado de una herramienta.
FORBIDDEN_FIELDS = frozenset(
    {
        "text",
        "body",
        "content",
        "message",
        "messages",
        "user_message",
        "response",
        "reply",
        "prompt",
        "transcript",
        "args",
        "arguments",
        "tool_args",
        "tool_result",
        "result",
        "payload",
        "phone",
        "customer_phone",
        "from_number",
        "to_number",
        "wa_id",
        "recipient",
    }
)

#: Lo que el objeto ``error`` admite como argumentos (log-record §2).
ERROR_ARGS = frozenset({"error", "error_kind", "error_code"})

#: Sustituidos por nombre (contrato §1, §3 y §5). Los de ``outbound.dispatcher.*``
#: se leen de la tabla del §2.
REPLACED = frozenset(
    {"inbound.persisted", "tool.error", "tool.run_failed", "llm.all_attempts_exhausted"}
)
REPLACED_PREFIXES = ("pipeline.skipped.",)


@dataclass(frozen=True)
class Closing:
    event: str
    fields: frozenset[str]
    tenant_always: bool


def _field_rows(section: str) -> list[tuple[str, str]]:
    """Las filas de la tabla ``| Campo | Cuándo | Valor |`` de un apartado. La
    tabla de resultados (``| `outcome` | Significa | … |``) no declara campos."""
    rows: list[tuple[str, str]] = []
    inside = False
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not line.startswith("|"):
            inside = False
            continue
        if cells[0] == "Campo":
            inside = True
            continue
        if inside and not set(cells[0]) <= {"-", ":"}:
            rows.append((cells[0], cells[1] if len(cells) > 1 else ""))
    return rows


def catalog() -> dict[str, Closing]:
    text = CONTRACT.read_text(encoding="utf-8")
    sections = re.split(r"^## \d+\. ", text, flags=re.MULTILINE)[1:]
    out: dict[str, Closing] = {}
    for section in sections:
        name = re.match(r"`([a-z_]+\.[a-z_]+)`", section)
        assert name, f"apartado sin nombre de evento: {section[:60]!r}"
        fields: set[str] = set()
        tenant_always = False
        for first, when in _field_rows(section):
            names = re.findall(r"`([a-z_]+)`", first)
            fields |= set(names)
            if names == ["tenant_id"] and when.startswith("siempre"):
                tenant_always = True
        if "error" in fields:
            fields |= ERROR_ARGS
        out[name.group(1)] = Closing(name.group(1), frozenset(fields), tenant_always)
    return out


def replaced_outbound() -> set[str]:
    section = CONTRACT.read_text(encoding="utf-8").split("## 2. ", 1)[1].split("## 3. ", 1)[0]
    return set(re.findall(r"`(outbound\.dispatcher\.[a-z_]+)`", section))


def violations(emissions: list[Emission], declared: dict[str, Closing]) -> list[str]:
    out: list[str] = []
    for e in emissions:
        spec = declared[e.event]
        if e.dynamic:
            out.append(f"{e.where} {e.event}: emite **kwargs; el contrato no se puede comprobar")
        if spec.tenant_always and "tenant_id" not in e.fields:
            out.append(f"{e.where} {e.event}: sin tenant_id explícito")
        leaked = sorted(e.fields & FORBIDDEN_FIELDS)
        if leaked:
            out.append(f"{e.where} {e.event}: campos de texto o teléfono {leaked}")
        undeclared = sorted(e.fields - spec.fields)
        if undeclared:
            out.append(f"{e.where} {e.event}: campos fuera del contrato {undeclared}")
    return out


def _event_name(first: ast.expr, constants: dict[str, str]) -> str | None:
    """El nombre (o su comienzo, en una f-string) que escribe una llamada."""
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    if isinstance(first, ast.JoinedStr) and first.values:
        head = first.values[0]
        if isinstance(head, ast.Constant) and isinstance(head.value, str):
            return head.value
    if isinstance(first, ast.Name):
        return constants.get(first.id)
    return None


def still_emitted(names: set[str], prefixes: tuple[str, ...]) -> list[str]:
    """Las llamadas de log que escriben un nombre sustituido, también con
    ``f"pipeline.skipped.{x}"`` o con una constante del módulo. Un contador que
    se llame igual (``nexus_mcp.metrics.TOOL_ERROR``) no es un evento."""
    found: list[str] = []
    for path, where in source_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        constants = {
            t.id: node.value.value
            for node in tree.body
            if isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
            for t in node.targets
            if isinstance(t, ast.Name)
        }
        for call in log_calls(tree):
            name = _event_name(call.args[0], constants)
            if name is not None and (name in names or name.startswith(prefixes)):
                found.append(f"{where}:{call.lineno} «{name}»")
    return found


# ── los tests ───────────────────────────────────────────────────────────────


def test_the_catalog_is_read_from_the_contract() -> None:
    declared = catalog()
    assert set(declared) == {
        "inbound.outcome",
        "outbound.outcome",
        "tool.call_complete",
        "cron.run_complete",
        "llm.call_complete",
    }
    assert {"message_id", "waiting_reason", "agent_id"} <= declared["inbound.outcome"].fields
    assert {"latency_ms", "provider_message_id", "error_code"} <= declared[
        "outbound.outcome"
    ].fields
    assert {"prompt_tokens", "cache_creation_input_tokens"} <= declared["llm.call_complete"].fields
    # Los valores de ``outcome`` no son campos.
    assert "sent" not in declared["outbound.outcome"].fields
    assert (
        not {"turn", "gated", "duplicate", "no_turn", "tenant_unknown"}
        & declared["inbound.outcome"].fields
    )
    assert "outcome" in declared["inbound.outcome"].fields
    assert not declared["cron.run_complete"].tenant_always
    assert all(declared[e].tenant_always for e in declared if e != "cron.run_complete")
    assert len(replaced_outbound()) == 13


def test_every_closing_event_is_emitted_and_honours_the_contract() -> None:
    declared = catalog()
    emissions, stray = sweep(set(declared))
    assert not stray, f"el nombre de un cierre aparece fuera de una emisión legible: {stray}"
    missing = sorted(set(declared) - {e.event for e in emissions})
    assert not missing, f"cierres del contrato que nadie escribe: {missing}"
    bad = violations(emissions, declared)
    assert not bad, "cierres que rompen su contrato:\n" + "\n".join(f"  - {b}" for b in bad)


def test_the_replaced_events_are_gone() -> None:
    left = still_emitted(set(REPLACED) | replaced_outbound(), REPLACED_PREFIXES)
    assert not left, "eventos sustituidos que se siguen escribiendo:\n" + "\n".join(
        f"  - {x}" for x in left
    )


def test_the_sweep_reads_a_level_alias_and_a_literal_splat() -> None:
    """Los dos patrones que usan los cierres: sin ellos, el barrido los daría
    por nombres sueltos o por ``**kwargs``."""
    from ._event_sweep import scan_source

    source = (
        "def f(log, failed):\n"
        "    write = log.warning if failed else log.info\n"
        "    write('outbound.outcome', tenant_id=1, outcome='sent')\n"
        "    log.info('http.request', **{'http.method': 'GET'}, tenant_id=1)\n"
        "    log.info('http.request', **extra)\n"
    )
    emissions, stray = scan_source(source, "x.py", {"outbound.outcome", "http.request"})
    assert not stray
    by_event = {(e.event, e.dynamic): e.fields for e in emissions}
    assert by_event[("outbound.outcome", False)] == {"tenant_id", "outcome"}
    assert by_event[("http.request", False)] == {"http.method", "tenant_id"}
    assert ("http.request", True) in by_event
