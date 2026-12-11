import type { formatosEs } from "./formatos.es";

/** Spec 103 (1.4.0), English. Every Spanish key must exist here (`tsc` checks it). */
export const formatosEn: Record<keyof typeof formatosEs, string> = {
  "app.inbox.media.play": "Play {name}",
  "app.inbox.media.pause": "Pause {name}",
  "app.inbox.media.loading": "Loading {name}",
  "app.inbox.link.hint": "Opens outside the app",
  "app.inbox.quote.said": "Replying to: {text}",
  "app.inbox.reactions.said": "Reactions: {list}",
};
