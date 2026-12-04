/**
 * Spec 088: the words of moving a client to another partner, of assigning one
 * and of the refusals around it (contracts/admin-api.md, data-model.md §3).
 * Pure, so the server actions, the screens and the tests share them; a
 * `"use server"` file may only export async functions.
 *
 * Kept apart from `SEND_ONLY_ERRORS`: `no_partner` means something else there.
 */

type Names = { from?: string; to?: string };

/** Each closed `detail.code` and blocker, in the operator's words. */
export function moveWords(names: Names = {}): Record<string, string> {
  const from = names.from ?? "el partner de origen";
  const to = names.to ?? "el partner de destino";
  return {
    // Facturación (§3) and the partner's page (§4).
    partner_required:
      "Un cliente con partner no puede pasar a ser cliente directo de Auphere: no tendría bolsa de la que cobrar.",
    move_requires_preview:
      "Cambiar de partner es un traslado: vuelve a elegir el partner para ver la vista previa antes de confirmar.",
    use_move:
      "Este cliente ya pertenece a otro partner. Para cambiarlo, usa «Partner» en su Facturación: hace el traslado completo.",
    // The refusals (data-model.md §3).
    ref_taken: `Esa referencia ya existe en ${to}. Escribe otra.`,
    destination_full: `No caben más clientes en ${to}: está en su tope de clientes.`,
    destination_inactive: `No se puede asignar a ${to}: no está activo.`,
    client_archived: "El cliente está archivado. Reactívalo antes de cambiar su partner.",
    destination_legacy_billing: `Todavía cobra con asignaciones antiguas, no con bolsas, así que no puede recibir a este cliente: trasladárselo podría devolver a todos los clientes de ${to} al cobro antiguo.`,
    workflow_packs: `Hay paquetes de flujos de trabajo de ${from} sobre este cliente. Quítalos antes de trasladarlo: si no, se borrarían.`,
    membership_from_partner_wallet:
      "Tiene una membresía que se paga del saldo de su partner. Cancélala antes: su cobro saltaría al destino a mitad de periodo.",
    same_partner: "El cliente ya pertenece a ese partner. Si sus registros no coinciden, guarda Facturación para repararlos.",
    no_partner: "El cliente no tiene partner: se asigna eligiéndolo en Facturación, sin traslado.",
    invalid_ref:
      "La referencia solo admite letras sin tilde, números, punto, guion, guion bajo y dos puntos, sin espacios, hasta 255 caracteres.",
    // The confirmation (§2).
    preview_stale: "Algo cambió desde la vista previa. Esta es la de ahora: revísala antes de confirmar.",
    move_blocked: "No se trasladó nada: apareció un motivo que lo impide.",
    // Payments (§6).
    payment_partner_changed:
      "Este pago se registró con otro partner, que ya no es el del cliente. Un pago de antes del traslado no se anula ni se abona después.",
    // Spec 079: the API's own check of the role.
    forbidden: "Tu cuenta no tiene permiso para cambiar la facturación de un cliente.",
    unknown_client: "Este cliente ya no existe.",
    unknown_partner: "Ese partner ya no existe.",
    // A repair with something of another partner still on the client (review F3), and its reasons.
    repair_requires_move:
      "No se puede arreglar desde aquí: otro partner aún tiene la bolsa, el acceso a la consola o las personas del cliente, y eso se hace con el traslado.",
    other_partner_bag: "Otro partner aún tiene la bolsa del cliente.",
    other_partner_client_access: "Otro partner aún tiene el acceso del cliente a la consola.",
    other_partner_people: "Otro partner aún tiene personas del cliente: accesos, invitaciones o teléfonos de la app.",
    // What passes (503): nothing was written, and trying again is enough.
    client_busy: "El cliente está en otra operación. Vuelve a intentarlo en unos segundos.",
    fx_unavailable: "No hay tipo de cambio ahora mismo. Vuelve a intentarlo más tarde.",
  };
}

/** The refusals that pass: the screen offers to try again. */
const TRANSIENT = new Set(["client_busy", "fx_unavailable"]);

export function isTransient(code: string | undefined): boolean {
  return code !== undefined && TRANSIENT.has(code);
}

/**
 * The refusals whose sentence is followed by each of their reasons. Not
 * `move_blocked`: the dialog reads the preview again, which lists them.
 */
const WITH_REASONS = new Set(["repair_requires_move"]);

/** A coded refusal in words: its sentence, then each reason when it is one that brings them. */
export function refusalText(code: string, blockers: readonly string[] = [], names: Names = {}): string {
  const words = moveWords(names);
  const sentence = words[code] ?? blockerText(code, names);
  if (!WITH_REASONS.has(code)) return sentence;
  return [sentence, ...blockers.map((b) => blockerText(b, names))].join(" ");
}

/**
 * A refusal of assigning or repairing a client's partner (Facturación, the
 * alta, linking from the partner's page). The API answers `move_blocked` with
 * its reasons there too, but nothing was being moved: only the reasons are said.
 */
export function assignRefusalText(code: string, blockers: readonly string[] = [], names: Names = {}): string {
  if (code !== "move_blocked") return refusalText(code, blockers, names);
  if (blockers.length === 0) return "No se pudo guardar el partner del cliente: hay un motivo que lo impide.";
  return blockers.map((b) => blockerText(b, names)).join(" ");
}

/** The reasons in a refusal's body (`detail.blockers[].code`); `[]` for anything else. */
export function refusalBlockers(body: unknown): string[] {
  const detail = typeof body === "object" && body !== null ? (body as { detail?: unknown }).detail : undefined;
  const blockers = typeof detail === "object" && detail !== null ? (detail as { blockers?: unknown }).blockers : undefined;
  if (!Array.isArray(blockers)) return [];
  return blockers.flatMap((b: unknown) => {
    const code = typeof b === "object" && b !== null ? (b as { code?: unknown }).code : undefined;
    return typeof code === "string" ? [code] : [];
  });
}

type Closed = Partial<
  Record<"api_keys" | "machines" | "signup_links" | "people" | "invitations" | "phones", number>
>;

function counted(n: number | undefined, one: string, many: string): string | null {
  return n && n > 0 ? `${n} ${n === 1 ? one : many}` : null;
}

/** What a move or a repair closed, one phrase each, leaving out what is zero. */
export function closedParts(closed: Closed): string[] {
  return [
    counted(closed.api_keys, "clave de API revocada", "claves de API revocadas"),
    counted(closed.machines, "máquina desenlazada", "máquinas desenlazadas"),
    counted(closed.signup_links, "enlace de alta revocado", "enlaces de alta revocados"),
    counted(closed.people, "persona sin acceso", "personas sin acceso"),
    counted(closed.invitations, "invitación anulada", "invitaciones anuladas"),
    counted(closed.phones, "teléfono cerrado", "teléfonos cerrados"),
  ].filter((p): p is string => p !== null);
}

/** The words with generic names, for the server actions. */
export const PARTNER_MOVE_ERRORS: Record<string, string> = moveWords();

/** A refusal of the preview, in words. An unknown code never shows as itself. */
export function blockerText(code: string, names: Names = {}): string {
  return moveWords(names)[code] ?? "Hay un motivo que impide el traslado y el panel todavía no sabe describirlo.";
}

/** What the move or a save of Facturación repairs (data-model.md §3, `issues`). */
export function repairText(code: string, names: Names = {}): string {
  const to = names.to ?? "su partner";
  switch (code) {
    case "links_disagree":
      return `Sus registros de pertenencia nombraban a partners distintos: quedan los dos en ${to}.`;
    case "no_link":
      return `Tenía partner sin vínculo, como lo dejaba el alta desde el panel: se crea el vínculo con ${to}.`;
    default:
      return "Sus registros de pertenencia no coincidían: quedan coherentes.";
  }
}

/** What the operator cannot tell apart on screen: case and surrounding spaces. */
function nameKey(name: string): string {
  return name.trim().toLowerCase();
}

/**
 * How each partner is named where the operator picks or confirms one (UI
 * audit of spec 088). Names equal but for case carry the first 8 characters of
 * their id, «name · 1a2b3c4d»: choosing the wrong one would move a client to
 * it. Not the slug: one partner's slug can be another's name. A suffix already
 * tells two names apart, so the rule stays literal.
 */
export function partnerLabels(partners: readonly { id: string; name: string }[]): Map<string, string> {
  const count = new Map<string, number>();
  for (const p of partners) count.set(nameKey(p.name), (count.get(nameKey(p.name)) ?? 0) + 1);
  return new Map(
    partners.map((p) => [
      p.id,
      (count.get(nameKey(p.name)) ?? 0) > 1 ? `${p.name.trim()} · ${p.id.slice(0, 8)}` : p.name,
    ]),
  );
}

const REF_UNSAFE = /[^a-z0-9]+/g;
const REF_MAX = 60;

/**
 * The reference the API proposes for a client without one, from its name
 * (`slugify_ref` in `services/tenant_lifecycle.py`): «Barbería Faro» →
 * «barberia-faro». The API adds «-2», «-3»… when it is taken; the panel
 * cannot know that, so it only sends the reference when the operator edits it.
 */
export function slugifyRef(name: string): string {
  const ascii = name.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();
  const slug = ascii.replace(REF_UNSAFE, "-").replace(/^-+|-+$/g, "").slice(0, REF_MAX).replace(/-+$/g, "");
  return slug || "cliente";
}
