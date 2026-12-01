import type { demoEs } from "./demo.es";

/** Spec 087 (Android como la demo), English. Every Spanish key must exist here (`tsc` checks it). */
export const demoEn: Record<keyof typeof demoEs, string> = {
  "demo.channel.why.agent": "{agent} answers on every connected channel. Filter to see just one.",
  "demo.channel.why": "Your agents answer on every connected channel. Filter to see just one.",
  "demo.offline.title": "No connection",
  "demo.offline.body": "You'll see it as soon as the network is back.",
  "demo.crash.title": "Something went wrong on this screen",
  "demo.crash.body": "Nothing was lost. Try again; if it happens again, write to contacto@auphere.com.",
  "demo.wait.dismiss": "Close the notice",
  "demo.filters.state": "Status",
  "demo.filters.clear": "Clear filters",
  "demo.filters.done": "Done",
  "demo.filters.button": "Filters: {summary}",
  "demo.search.close": "Close search",
  "demo.settings.appearance": "Appearance",
  "demo.settings.appearance.system": "System",
  "demo.settings.appearance.light": "Light",
  "demo.settings.appearance.dark": "Dark",
  "demo.settings.appearance.hint": "System follows your phone, also when it changes at night.",
  "demo.settings.language": "Language",
  "demo.settings.language.es": "Español",
  "demo.settings.language.en": "English",
  "demo.settings.autoclose": "Close inactive chats",
  "demo.settings.autoclose.why": "So the Inbox doesn't fill up with old chats: the ones the agent handles close after this long without messages. The ones waiting for a person or that you handle stay open.",
};
