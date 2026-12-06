import { describe, expect, it } from "vitest";

import type { TemplateList, TemplateRow } from "@/lib/backend/channels";

import { escalationTemplateState } from "../escalation-template";

const BODY = { type: "BODY", text: "Cliente: {{1}}. Motivo: {{2}}." };

function row(over: Partial<TemplateRow> = {}): TemplateRow {
  return {
    id: "1",
    name: "alert_escalation_v1",
    language: "es",
    category: "UTILITY",
    status: "APPROVED",
    quality_score: null,
    components: [BODY],
    rejection_reason: null,
    suggested_action: "none",
    last_event_at: null,
    ...over,
  } as TemplateRow;
}

const list = (...items: TemplateRow[]): TemplateList => ({ items, approved: 0, rejected: 0, pending: 0 });
const kind = (l: TemplateList | null) => escalationTemplateState(l).kind;

describe("escalationTemplateState (spec 095, 2.3 y 2.4)", () => {
  it("dice cada estado de la plantilla, y «no se sabe» sin lista", () => {
    expect(kind(null)).toBe("unknown");
    expect(kind(list(row({ name: "atencion_humana_cliente_v2" })))).toBe("missing");
    expect(kind(list(row({ status: "PENDING" })))).toBe("pending");
    expect(kind(list(row({ status: "REJECTED" })))).toBe("rejected");
    expect(kind(list(row({ status: "PAUSED" })))).toBe("paused");
    expect(kind(list(row()))).toBe("fits");
  });

  it("aprobada con otra forma: otras variables, cabecera con imagen o botón con variable", () => {
    expect(kind(list(row({ components: [{ type: "BODY", text: "Hola {{cliente}}, {{motivo}}" }] })))).toBe("wrong_shape");
    expect(kind(list(row({ components: [{ type: "HEADER", format: "IMAGE" }, BODY] })))).toBe("wrong_shape");
    const url = { type: "BUTTONS", buttons: [{ type: "URL", text: "Ver", url: "https://ejemplo.es/{{1}}" }] };
    expect(kind(list(row({ components: [BODY, url] })))).toBe("wrong_shape");
    const fixed = { type: "BUTTONS", buttons: [{ type: "QUICK_REPLY", text: "Visto" }] };
    expect(kind(list(row({ components: [{ type: "HEADER", format: "TEXT", text: "Aviso" }, BODY, fixed] })))).toBe("fits");
  });

  it("con varios idiomas manda el que usaría el envío: el aprobado, y el español primero", () => {
    const state = escalationTemplateState(list(row({ language: "en", status: "APPROVED" }), row({ language: "es", status: "REJECTED" })));
    expect(state).toMatchObject({ kind: "fits", row: { language: "en" } });
    const both = escalationTemplateState(list(row({ language: "en_US" }), row({ language: "es_CL" })));
    expect(both).toMatchObject({ row: { language: "es_CL" } });
  });
});
