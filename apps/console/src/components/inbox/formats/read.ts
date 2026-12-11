import type { InboxDetails, InboxFormat } from "@/lib/backend/inbox";

/**
 * Spec 103: reading `details` without trusting it. It comes from a provider
 * and, for the agent's buttons, from the model without validation (research
 * R7) — every reader takes what has the right type and drops the rest, and
 * returns `null` when nothing usable is left, so the bubble falls back to the
 * readable `text` the API always sends.
 */

const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const obj = (v: unknown): Record<string, unknown> | null => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null);

/** Only `http(s)` (6.4). Anything else — `javascript:`, `ftp:`, a bare word — is not a link. */
export function httpUrl(v: unknown): string | null {
  const raw = str(v);
  if (!raw) return null;
  try {
    const url = new URL(raw);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
  } catch {
    return null;
  }
}

const MAP = /^https:\/\/www\.google\.com\/maps\/search\/\?api=1&query=(-?\d{1,3}(?:\.\d+)?),(-?\d{1,3}(?:\.\d+)?)$/;

/**
 * «Abrir en el mapa» (D6): only the link the API built from validated
 * coordinates — two numbers in range, nothing the customer wrote. Rebuilt from
 * those numbers, so no other character ever reaches the `href`.
 */
export function mapUrl(details: Record<string, unknown>): string | null {
  const given = typeof details.map_url === "string" ? MAP.exec(details.map_url) : null;
  const lat = given ? Number(given[1]) : typeof details.lat === "number" ? details.lat : NaN;
  const lon = given ? Number(given[2]) : typeof details.lon === "number" ? details.lon : NaN;
  if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) return null;
  return `https://www.google.com/maps/search/?api=1&query=${lat.toFixed(6)},${lon.toFixed(6)}`;
}

export type LocationView = { name: string | null; address: string | null; map: string | null };
export function readLocation(d: InboxDetails | null | undefined): LocationView | null {
  const o = obj(d);
  if (!o) return null;
  const view = { name: str(o.name), address: str(o.address), map: mapUrl(o) };
  return view.name || view.address || view.map ? view : null;
}

export type ContactView = { name: string; phones: string[] };
export function readContacts(d: InboxDetails | null | undefined): ContactView[] | null {
  const out = list(obj(d)?.contacts)
    .map(obj)
    .flatMap((c) => {
      const name = str(c?.name);
      const phones = list(c?.phones).map(str).filter((p): p is string => p !== null);
      return name || phones.length ? [{ name: name ?? phones[0]!, phones: name ? phones : phones.slice(1) }] : [];
    });
  return out.length ? out : null;
}

export function readReply(d: InboxDetails | null | undefined): string | null {
  return str(obj(d)?.title);
}

/** `quantity` may not come (the API sends `null`): then only the reference is shown. */
export type OrderItem = { product: string; quantity: number | null; price: number | null; currency: string | null };
export type OrderView = { items: OrderItem[]; total: { amount: number; currency: string } | null; note: string | null };
const num = (v: unknown): number | null => {
  const n = typeof v === "number" ? v : typeof v === "string" && v.trim() ? Number(v) : NaN;
  return Number.isFinite(n) ? n : null;
};
export function readOrder(d: InboxDetails | null | undefined): OrderView | null {
  const o = obj(d);
  const items = list(o?.items)
    .map(obj)
    .flatMap((i) => {
      const product = str(i?.product_id) ?? (typeof i?.product_id === "number" ? String(i.product_id) : null);
      const quantity = num(i?.quantity);
      if (!product) return [];
      return [{ product, quantity, price: num(i?.price), currency: str(i?.currency) }];
    });
  if (!items.length) return null;
  const t = obj(o?.total);
  const amount = num(t?.amount);
  const currency = str(t?.currency);
  return { items, total: amount !== null && currency ? { amount, currency } : null, note: str(o?.note) };
}

export type SharedView = { url: string | null; text: string | null; caption: string | null; relation: "mention" | "reply" | null };
/** `url` is a link only if `http(s)`; anything else is shown as text, never as a link (6.4). */
export function readShared(d: InboxDetails | null | undefined): SharedView | null {
  const o = obj(d);
  if (!o) return null;
  const url = httpUrl(o.url);
  const relation = o.relation === "mention" || o.relation === "reply" ? o.relation : null;
  return { url, text: url ? null : str(o.url), caption: str(o.caption), relation };
}

export type InteractiveView = { header: string | null; body: string; footer: string | null; options: string[]; cta: { text: string; url: string } | null };
export function readInteractive(d: InboxDetails | null | undefined): InteractiveView | null {
  const o = obj(d);
  const body = str(o?.body);
  if (!o || !body) return null;
  const options = list(o.options).map(str).filter((s): s is string => s !== null);
  const c = obj(o.cta);
  const ctaUrl = httpUrl(c?.url);
  const ctaText = str(c?.text);
  return { header: str(o.header), body, footer: str(o.footer), options, cta: ctaUrl && ctaText ? { text: ctaText, url: ctaUrl } : null };
}

export type TemplateView = { name: string; values: Array<{ name: string | null; value: string }> };
export function readTemplate(d: InboxDetails | null | undefined): TemplateView | null {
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

export function readUnsupported(d: InboxDetails | null | undefined): string | null {
  return str(obj(d)?.what);
}

/** The formats painted as a file (with their caption) rather than as a card. */
export const FILE_FORMATS: ReadonlySet<InboxFormat> = new Set(["image", "sticker", "audio", "video", "document"]);

/**
 * Partial state (6.1): what a browser cannot play is offered as a download.
 * An allowlist of what Chrome, Safari and Firefox all play — not
 * `canPlayType`, which answers «maybe» and nothing in jsdom. An unknown type
 * is tried; if it fails, the error state also offers the download.
 */
const PLAYABLE: Record<"audio" | "video", ReadonlySet<string>> = {
  audio: new Set(["audio/mpeg", "audio/mp3", "audio/mp4", "audio/aac", "audio/x-m4a", "audio/m4a", "audio/ogg", "audio/opus", "audio/webm", "audio/wav", "audio/x-wav", "audio/wave"]),
  video: new Set(["video/mp4", "video/webm"]),
};
export function playable(kind: "audio" | "video", mime: string | null | undefined): boolean {
  const base = (mime ?? "").split(";")[0]!.trim().toLowerCase();
  return !base || PLAYABLE[kind].has(base);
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
