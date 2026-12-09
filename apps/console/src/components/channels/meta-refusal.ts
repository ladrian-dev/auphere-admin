/**
 * Meta's refusal of a template, as the API words it for the partner: «Meta
 * rechazó <la creación|el borrado> de la plantilla: <Meta's reason>»
 * (`meta_error_to_http` in `services/whatsapp_templates.py`: a 422 or a 502
 * without a code; spec 075).
 *
 * The one failure whose `message` is shown (bug
 * mensaje-del-servidor-en-pantalla, 2026-12-09): the reason is what tells the
 * partner what to change. Anything else is said by `actionErrorText`, never
 * with the API's detail. The right fix is a `meta_rejected` code with the
 * reason in `info`; until the API sends one, this is how it is recognised.
 */
export function metaRefusal(res: { code?: string | null; message: string }): string | null {
  // eslint-disable-next-line no-restricted-syntax -- see above
  return !res.code && res.message.startsWith("Meta rechazó") ? res.message : null;
}
