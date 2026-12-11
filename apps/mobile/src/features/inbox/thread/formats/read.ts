import type { ThreadItem } from "@/api/endpoints";
import type { MessageKey } from "@/i18n/t";

/**
 * Spec 103: reading a message's format and `details` without trusting them —
 * the same readers as the console's (`apps/console/src/components/inbox/formats/read.ts`).
 * `details` comes from a provider and, for the agent's buttons, from the model
 * without validation (research R7): every reader keeps what has the right type
 * and returns `null` when nothing usable is left, so the bubble falls back to
 * the readable `text` the API always sends. No `URL` here: Hermes and Node
 * parse it differently, so links are checked with a pattern (as `demo/http.ts`).
 */

export type Format = NonNullable<ThreadItem["format"]>;
export type FileKind = "image" | "sticker" | "audio" | "video" | "document";
type Details = ThreadItem["details"];

const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const obj = (v: unknown): Record<string, unknown> | null => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null);
const num = (v: unknown): number | null => {
  const n = typeof v === "number" ? v : typeof v === "string" && v.trim() ? Number(v) : NaN;
  return Number.isFinite(n) ? n : null;
};

/** A file kind the API names (`media.kind`), as one of the five the Bandeja paints. */
export function fileKind(kind: string | null | undefined): FileKind {
  return kind === "image" || kind === "sticker" || kind === "audio" || kind === "video" ? kind : "document";
}

/** The kind, if this version knows it; `null` for one it does not (a story's picture, whatever comes next). */
export function knownKind(kind: string | null | undefined): FileKind | null {
  return kind === "image" || kind === "sticker" || kind === "audio" || kind === "video" || kind === "document" ? kind : null;
}

/** The message's format; an API before the 103 (no `format`): the file says what it is, the rest is text. */
export function formatOf(item: Pick<ThreadItem, "format" | "media">): Format {
  if (item.format) return item.format;
  return item.media?.kind ? fileKind(item.media.kind) : "text";
}

/** The formats painted as a file (with their caption) rather than as a card. */
export const FILE_FORMATS: ReadonlySet<Format> = new Set<Format>(["image", "sticker", "audio", "video", "document"]);

/** Rows that are not a bubble of their own (D3): a reaction sits on its message, an edit or a deletion is a line. */
export function isChangeRow(item: Pick<ThreadItem, "type" | "format">): boolean {
  return item.type === "message" && (item.format === "reaction" || item.format === "edit" || item.format === "delete");
}

/** Deleted by the customer (decision 2): `deleted` from the 103 on, `unsent` as before (Instagram, Messenger). */
export function isDeleted(item: Pick<ThreadItem, "deleted" | "unsent">): boolean {
  return Boolean(item.deleted || item.unsent);
}

// ── links (6.4) ───────────────────────────────────────────────────────

/** `http(s)` only, no spaces or controls: `javascript:`, `tel:`, a bare word — none is a link. */
const HTTP = /^https?:\/\/[^\s/?#]+[^\s]*$/i;
export function httpUrl(v: unknown): string | null {
  const raw = str(v)?.trim() ?? null;
  return raw && HTTP.test(raw) && !/[\u0000-\u001f\u007f]/.test(raw) ? raw : null;
}

const MAP = /^https:\/\/www\.google\.com\/maps\/search\/\?api=1&query=(-?\d{1,3}(?:\.\d+)?),(-?\d{1,3}(?:\.\d+)?)$/;

/**
 * «Abrir en el mapa» (D6): only the link the API built from validated
 * coordinates — two numbers in range, nothing the customer wrote. Rebuilt from
 * those numbers, so no other character ever reaches the browser.
 */
export function mapUrl(details: Record<string, unknown>): string | null {
  const given = typeof details.map_url === "string" ? MAP.exec(details.map_url) : null;
  const lat = given ? Number(given[1]) : typeof details.lat === "number" ? details.lat : NaN;
  const lon = given ? Number(given[2]) : typeof details.lon === "number" ? details.lon : NaN;
  if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) return null;
  return `https://www.google.com/maps/search/?api=1&query=${lat.toFixed(6)},${lon.toFixed(6)}`;
}

// ── the cards ─────────────────────────────────────────────────────────

export type LocationView = { name: string | null; address: string | null; map: string | null };
export function readLocation(d: Details): LocationView | null {
  const o = obj(d);
  if (!o) return null;
  const view = { name: str(o.name), address: str(o.address), map: mapUrl(o) };
  return view.name || view.address || view.map ? view : null;
}

export type ContactView = { name: string; phones: string[] };
/** Without a name, the first phone is the name; without a phone, only the name. */
export function readContacts(d: Details): ContactView[] | null {
  const out = list(obj(d)?.contacts)
    .map(obj)
    .flatMap((c) => {
      const name = str(c?.name);
      const phones = list(c?.phones).map(str).filter((p): p is string => p !== null);
      return name || phones.length ? [{ name: name ?? phones[0]!, phones: name ? phones : phones.slice(1) }] : [];
    });
  return out.length ? out : null;
}

export function readReply(d: Details): string | null {
  return str(obj(d)?.title);
}

/** `quantity` may not come (the API sends `null`): then only the reference is shown. */
export type OrderItem = { product: string; quantity: number | null; price: number | null; currency: string | null };
export type OrderView = { items: OrderItem[]; total: { amount: number; currency: string } | null; note: string | null };
export function readOrder(d: Details): OrderView | null {
  const o = obj(d);
  const items = list(o?.items)
    .map(obj)
    .flatMap((i) => {
      const product = str(i?.product_id) ?? (typeof i?.product_id === "number" ? String(i.product_id) : null);
      if (!product) return [];
      return [{ product, quantity: num(i?.quantity), price: num(i?.price), currency: str(i?.currency) }];
    });
  if (!items.length) return null;
  const t = obj(o?.total);
  const amount = num(t?.amount);
  const currency = str(t?.currency);
  return { items, total: amount !== null && currency ? { amount, currency } : null, note: str(o?.note) };
}

export type SharedView = { url: string | null; text: string | null; caption: string | null; relation: "mention" | "reply" | null };
/** `url` is a link only if `http(s)`; anything else is shown as text, never as a link (6.4). */
export function readShared(d: Details): SharedView | null {
  const o = obj(d);
  if (!o) return null;
  const url = httpUrl(o.url);
  const relation = o.relation === "mention" || o.relation === "reply" ? o.relation : null;
  return { url, text: url ? null : str(o.url), caption: str(o.caption), relation };
}

export type InteractiveView = { header: string | null; body: string; footer: string | null; options: string[]; cta: { text: string; url: string } | null };
export function readInteractive(d: Details): InteractiveView | null {
  const o = obj(d);
  const body = str(o?.body);
  if (!o || !body) return null;
  const options = list(o.options).map(str).filter((s): s is string => s !== null);
  const c = obj(o.cta);
  const url = httpUrl(c?.url);
  const text = str(c?.text);
  return { header: str(o.header), body, footer: str(o.footer), options, cta: url && text ? { text, url } : null };
}

export type TemplateView = { name: string; values: { name: string | null; value: string }[] };
export function readTemplate(d: Details): TemplateView | null {
  const o = obj(d);
  const name = str(o?.name);
  if (!o || !name) return null;
  const values = list(o.values)
    .map(obj)
    .flatMap((v) => {
      const value = str(v?.value) ?? (typeof v?.value === "number" ? String(v.value) : null);
      return value ? [{ name: str(v?.name), value }] : [];
    });
  return { name, values };
}

export function readUnsupported(d: Details): string | null {
  return str(obj(d)?.what);
}

// ── files ─────────────────────────────────────────────────────────────

/**
 * Partial state (6.1): what this phone's player cannot play is offered to open
 * elsewhere. Two limits, not the browser's list:
 *
 * - the route (`inbox_media.py`) serves with its own type only its
 *   `INLINE_TYPES`; anything else arrives as `application/octet-stream` on a
 *   URL with no extension, and AVPlayer then fails (an M4A declared
 *   `audio/x-m4a` did, T030) — so only those types are tried;
 * - of those, iOS keeps what was seen playing (T030, 2026-12-11, iOS 26
 *   simulator, through a stub of the route with Bearer and ranges): Ogg/Opus
 *   (the WhatsApp voice note), M4A, ADTS AAC, MP3 and MP4 video. AMR and 3GPP
 *   were not measured there and are opened elsewhere. Android (Media3 plays all
 *   of them) is not measured yet: the emulator run is pending.
 *
 * Without a type the player tries; if it fails, the error state also offers to open it.
 */
const PLAYABLE: Record<"ios" | "android", Record<"audio" | "video", ReadonlySet<string>>> = {
  ios: {
    audio: new Set(["audio/ogg", "audio/mpeg", "audio/mp4", "audio/aac"]),
    video: new Set(["video/mp4"]),
  },
  android: {
    audio: new Set(["audio/ogg", "audio/mpeg", "audio/mp4", "audio/aac", "audio/amr"]),
    video: new Set(["video/mp4", "video/3gpp"]),
  },
};
export function playable(kind: "audio" | "video", mime: string | null | undefined, os: "ios" | "android"): boolean {
  const base = (mime ?? "").split(";")[0]!.trim().toLowerCase();
  return !base || PLAYABLE[os][kind].has(base);
}

const DOC_TYPES: Record<string, string> = {
  "application/pdf": "PDF",
  "application/msword": "Word",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word",
  "application/vnd.ms-excel": "Excel",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "Excel",
  "application/vnd.ms-powerpoint": "PowerPoint",
  "application/vnd.openxmlformats-officedocument.presentationml.presentation": "PowerPoint",
  "text/csv": "CSV",
  "text/plain": "TXT",
  "application/zip": "ZIP",
};

/** «PDF», «Word», or the extension of the name (`.HEIC` → «HEIC»); `null` if neither says. */
export function docType(mime: string | null | undefined, filename: string | null | undefined): string | null {
  const known = DOC_TYPES[(mime ?? "").split(";")[0]!.trim().toLowerCase()];
  if (known) return known;
  const ext = /\.([a-z0-9]{1,8})$/i.exec(filename ?? "")?.[1];
  return ext ? ext.toUpperCase() : null;
}

/** «12 KB», «1,5 MB»: a file's size in the person's language; nothing when the API did not say. */
export function fileSize(bytes: number | null | undefined, locale: string): string | null {
  if (bytes == null || !Number.isFinite(bytes) || bytes <= 0) return null;
  const n = (v: number, digits: number) => new Intl.NumberFormat(locale, { maximumFractionDigits: digits }).format(v);
  if (bytes < 1024) return `${n(bytes, 0)} B`;
  if (bytes < 1024 * 1024) return `${n(Math.round(bytes / 1024), 0)} KB`;
  return `${n(bytes / (1024 * 1024), 1)} MB`;
}

/** «0:07», «1:02:05»: a player's seconds. */
export function duration(seconds: number | null | undefined): string | null {
  if (seconds == null || !Number.isFinite(seconds) || seconds <= 0) return null;
  const s = Math.round(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${r}` : `${m}:${r}`;
}

// ── words (7.1): every key literal, never `inbox.media.${kind}` ───────

/** The name of each format for the screen reader and the list, in the interface's language. */
export function formatKey(format: Format): MessageKey | null {
  switch (format) {
    case "image":
      return "inbox.media.image";
    case "sticker":
      return "inbox.format.sticker";
    case "audio":
      return "inbox.media.audio";
    case "video":
      return "inbox.media.video";
    case "document":
      return "inbox.media.document";
    case "location":
      return "inbox.format.location";
    case "contacts":
      return "inbox.format.contacts";
    case "interactive_reply":
      return "inbox.format.reply";
    case "order":
      return "inbox.format.order";
    case "shared":
      return "inbox.format.shared";
    case "story":
      return "inbox.format.story";
    case "template":
      return "inbox.format.template";
    case "interactive":
      return "inbox.format.interactive";
    case "unsupported":
      return "inbox.format.unsupported";
    case "edit":
      return "inbox.format.edit";
    case "delete":
      return "inbox.format.delete";
    default:
      return null;
  }
}

/** Why the agent did not answer (102), in words; a reason this version does not know says nothing — never the code. */
export function noReplyKey(reason: string | null | undefined): MessageKey | null {
  switch (reason) {
    case "reaction":
      return "inbox.noReply.reaction";
    case "edit":
      return "inbox.noReply.edit";
    case "delete":
      return "inbox.noReply.delete";
    case "closing":
      return "inbox.noReply.closing";
    case "unreadable_repeat":
      return "inbox.noReply.unreadable_repeat";
    case "human_takeover":
      return "inbox.noReply.human_takeover";
    case "paused":
      return "inbox.noReply.paused";
    default:
      return null;
  }
}

/**
 * The thread as the 1.4.0 paints it (D3): a reaction row is not a bubble — it
 * sits on its message — and only stays to say why the agent did not answer it;
 * without a reason it is nothing, and leaves no day line behind.
 */
export function visibleItems(items: readonly ThreadItem[]): ThreadItem[] {
  return items.filter((i) => !(i.type === "message" && i.format === "reaction" && !noReplyKey(i.no_reply_reason)));
}
