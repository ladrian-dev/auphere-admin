/**
 * Spec 103 (1.4.0): what the phone says about each format and the console
 * does not — its player and the sentences the screen reader hears for a
 * bubble. The names of the formats are the console's (`lite.gen.ts`).
 */
export const formatosEs = {
  "app.inbox.media.play": "Reproducir {name}",
  "app.inbox.media.pause": "Pausar {name}",
  "app.inbox.media.loading": "Cargando {name}",
  "app.inbox.link.hint": "Se abre fuera de la app",
  "app.inbox.quote.said": "Responde a: {text}",
  "app.inbox.reactions.said": "Reacciones: {list}",
} as const;
