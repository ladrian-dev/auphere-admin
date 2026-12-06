import { templateVariables, type SystemVariables, type TemplateDraft } from "@nexus/ui";

import type { TemplateList, TemplateRow } from "@/lib/backend/channels";

/**
 * La plantilla de aviso de escalado (spec 095). El aviso por WhatsApp sale del
 * número del canal solo si su cuenta tiene esta plantilla aprobada, y la manda
 * con dos variables de cuerpo: `{{1}}` el cliente y `{{2}}` el motivo. El
 * nombre es fijo: es el que busca el envío.
 */
export const ESCALATION_TEMPLATE = "alert_escalation_v1";

/** Lo que el envío rellena, como lo dice la API en cada fila (`system_variables`). */
export const ESCALATION_VARIABLES: SystemVariables = { mode: "exact", variables: ["1", "2"] };

/**
 * El borrador que propone la página (3.1, 3.2): utilidad, en español, con un
 * ejemplo por variable. Se lee bien con el resumen encendido y con el apagado,
 * cuando el aviso manda «un cliente» y «lo verás en la Bandeja». Va en español
 * aunque la consola esté en otro idioma: es el idioma de la plantilla.
 */
export const ESCALATION_DRAFT: TemplateDraft = {
  name: ESCALATION_TEMPLATE,
  language: "es",
  category: "UTILITY",
  header: "",
  body: "Una conversación pasó a una persona del equipo. Cliente: {{1}}. Motivo: {{2}}. Gracias por atenderla pronto.",
  footer: "",
  buttons: [],
  examples: { "1": "Lucía", "2": "Quiere cambiar la hora de su cita" },
};

export type EscalationTemplateState =
  /** La lista no llegó (sin WhatsApp conectado o Meta no respondió): no se sabe. */
  | { kind: "unknown" }
  | { kind: "missing" }
  | { kind: "pending"; row: TemplateRow }
  | { kind: "rejected"; row: TemplateRow }
  | { kind: "paused"; row: TemplateRow }
  | { kind: "wrong_shape"; row: TemplateRow }
  | { kind: "fits"; row: TemplateRow };

const RANK: Record<string, number> = { APPROVED: 0, REJECTED: 2, PAUSED: 3, DISABLED: 3 };
// Borrada o en camino: para el aviso es como si no estuviera.
const GONE = new Set(["DELETED", "PENDING_DELETION", "ARCHIVED"]);
const status = (row: TemplateRow) => (row.status ?? "").toUpperCase();
const spanish = (row: TemplateRow) => row.language.toLowerCase().startsWith("es");

/**
 * El estado de la plantilla de aviso, leído de la misma lista que pinta la
 * tabla de plantillas (2.4). Con varios idiomas manda el que usaría el envío:
 * el aprobado, y entre ellos el español.
 */
export function escalationTemplateState(list: TemplateList | null | undefined): EscalationTemplateState {
  if (!list) return { kind: "unknown" };
  const rows = list.items
    .filter((r) => r.name === ESCALATION_TEMPLATE && !GONE.has(status(r)))
    .sort(
      (a, b) =>
        (RANK[status(a)] ?? 1) - (RANK[status(b)] ?? 1) ||
        Number(spanish(b)) - Number(spanish(a)) ||
        a.language.localeCompare(b.language),
    );
  const row = rows[0];
  if (!row) return { kind: "missing" };
  switch (status(row)) {
    case "APPROVED":
      return fitsEscalationShape(row.components) ? { kind: "fits", row } : { kind: "wrong_shape", row };
    case "REJECTED":
      return { kind: "rejected", row };
    case "PAUSED":
    case "DISABLED":
      return { kind: "paused", row };
    default:
      // PENDING, IN_APPEAL o cualquier otro que Meta tenga en sus manos.
      return { kind: "pending", row };
  }
}

const FIXED_BUTTONS = new Set(["QUICK_REPLY", "URL", "PHONE_NUMBER"]);

/**
 * La forma del aviso (1.5), con lo que Meta lista: en el cuerpo `{{1}}` y
 * `{{2}}` y nada más, y nada que rellenar fuera de él (ni cabecera con imagen
 * o variable, ni botones con variable). Los botones fijos no estorban.
 */
export function fitsEscalationShape(components: Array<Record<string, unknown>>): boolean {
  let body: string[] = [];
  for (const c of components) {
    const type = String(c.type ?? "").toUpperCase();
    if (type === "HEADER") {
      if (String(c.format ?? "TEXT").toUpperCase() !== "TEXT" || String(c.text ?? "").includes("{{")) return false;
    } else if (type === "BODY") {
      body = templateVariables(String(c.text ?? ""));
    } else if (type === "BUTTONS") {
      const buttons = Array.isArray(c.buttons) ? (c.buttons as Array<Record<string, unknown>>) : [];
      for (const b of buttons) {
        if (!FIXED_BUTTONS.has(String(b.type ?? "").toUpperCase()) || String(b.url ?? "").includes("{{")) return false;
      }
    }
  }
  return body.length === ESCALATION_VARIABLES.variables.length && ESCALATION_VARIABLES.variables.every((v) => body.includes(v));
}
