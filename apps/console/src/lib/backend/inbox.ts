import type { Call } from "../backend";
import { q } from "../backend";

/**
 * Lane `inbox` (spec 030, US5–US10): the client's Bandeja de entrada, all
 * under `/console/lite/inbox/*`. The only console calls that carry message
 * bodies (C8 exception, ADR-041) — and only a client person with the
 * `inbox` module reaches them. No client reference travels: the API takes
 * the client from the verified person and runs every read under its RLS.
 */
export type InboxFilter = "all" | "unread" | "waiting" | "resolved";
export type InboxState = "agent" | "waiting" | "person" | "resolved";
export type InboxAuthorKind = "contact" | "agent" | "member" | "operator" | "system";

export type InboxAuthor = { kind: InboxAuthorKind; name: string | null; is_me: boolean };

export type InboxConversation = {
  id: string;
  /** `has_avatar`: Instagram / Messenger picture, served by the BFF (never a storage link). */
  contact: { name: string; handle: string; initials: string; has_avatar?: boolean };
  channel: { kind: string };
  agent: { id: string; name: string } | null;
  state: InboxState;
  /** Spec 045 (R3.1): why and since when it waits for a person; `null` unless `state = "waiting"`. */
  waiting: InboxWaiting | null;
  assignee: InboxAuthor | null;
  /** Spec 103 (3.1): `preview` is the readable summary of `format` («Foto», «Documento · menu.pdf»). */
  last_message: { at: string; author: InboxAuthor; preview: string; has_media: boolean; format?: InboxFormat | null } | null;
  unread: boolean;
  tags: string[];
  /** Spec 047 (50.7, 53.2): «La atiende {agente}», también con un solo agente o tras una derivación de Recepción. */
  handled_by_agent?: { id: string; name: string } | null;
  /** Spec 047 (50.7): why it waits, the code of `events.md` §2. */
  waiting_reason?: string | null;
};

/** The agent's last escalation: its reason (it may leave none) and when it happened. */
export type InboxWaiting = { reason: string | null; since: string };

export type InboxCounts = { unread: number; waiting: number };

export type InboxPage = {
  items: InboxConversation[];
  next_cursor: string | null;
  counts: InboxCounts;
  /** Whether the client has any conversation at all — tells an empty inbox from an empty filter. */
  has_any: boolean;
  channel_kinds: string[];
  /** Spec 056 (6.2): how many are resolved when «Abiertas» (`all`, no search, agent or channel) comes back empty; else 0. */
  resolved?: number;
};

export type InboxActivity = { kind: string; at: string; actor: InboxAuthor; detail: string | null };

export type InboxDetail = {
  id: string;
  state: InboxState;
  assignee: InboxAuthor | null;
  agent: { id: string; name: string } | null;
  /** `If-Match` for take over / give back: who answers changed since you looked → 412. */
  control_version: number;
  /** `agent_open` (spec 049, 7.3): the agent can still answer. Only differs from `open` on Instagram and Messenger with Human Agent. */
  window: { open: boolean; closes_at: string | null; agent_open?: boolean };
  channel: { kind: string; connected: boolean };
  /**
   * `username` (spec 082, 5.4): the WhatsApp username, painted as «@usuario».
   * `customer_id` and `can_book` (spec 086, contract §4): the contact, and whether
   * whoever looks has Reservas — «Crear reserva» opens «Nueva reserva» with it.
   * Optional: an API without them offers no «Crear reserva».
   */
  contact: {
    name: string;
    handle: string;
    first_message_at: string | null;
    conversations: number;
    has_avatar?: boolean;
    username?: string | null;
    customer_id?: string | null;
    can_book?: boolean;
  };
  summary: string | null;
  /** The reason of the last escalation: a code of `events.md` §2 or the agent's own words. */
  waiting_reason: string | null;
  /** Spec 047 (50.7): why it waits, always the column's code (`waiting_reason` keeps the agent's words). */
  waiting_code?: string | null;
  /** Spec 045 (R3.2): when the agent asked for a person; `null` unless `state = "waiting"`. */
  waiting_since: string | null;
  /** Spec 047 (50.7, 53.2): who answers it now — the agent Recepción handed it to, if any. */
  handled_by_agent?: { id: string; name: string } | null;
  tags: string[];
  note: { body: string; updated_at: string | null };
  activity: InboxActivity[];
  /** Spec 076 (2.1): the ad or post the contact came from — their last click on this number. */
  ad_origin?: InboxAdOrigin | null;
};

export type InboxAdOrigin = { kind: "ad" | "post"; headline: string | null; url: string | null };

/**
 * Spec 103 (contract `inbox-thread.md`): `mime`, `size_bytes` and `stored` are
 * new and optional — an API without them paints the file as before. `stored:
 * false` means there is no copy: the Inbox says so without asking for it.
 */
export type InboxMedia = {
  kind: string | null;
  filename: string | null;
  transcript: string | null;
  mime?: string | null;
  size_bytes?: number | null;
  stored?: boolean;
};

/**
 * Spec 103 (D1): what the message is. `kind` stays the type of **event**. An
 * API without `format` (before the 103) paints the message as it always did.
 */
export type InboxFormat =
  | "text"
  | "image"
  | "sticker"
  | "audio"
  | "video"
  | "document"
  | "location"
  | "contacts"
  | "interactive_reply"
  | "order"
  | "shared"
  | "story"
  | "edit"
  | "delete"
  | "unsupported"
  | "template"
  | "interactive"
  | "reaction";

/** Spec 102 (`ck_messages_no_reply_reason`): why the agent did not answer this message. */
export type InboxNoReplyReason = "reaction" | "edit" | "delete" | "closing" | "unreadable_repeat" | "human_takeover" | "paused";

/**
 * Spec 103 (D4): the quoted message, only from the same conversation. The API
 * (`QuoteOut`) always sends the four fields: `missing` (not stored) and
 * `deleted` (its text is not given) are flags, not variants.
 */
export type InboxQuote = { text?: string | null; author?: InboxAuthor | null; missing?: boolean; deleted?: boolean };

/** Spec 103 (D3): the last reaction of each author on this message; removed ones do not come. */
export type InboxReaction = { emoji: string; author: InboxAuthor };

/**
 * What can be shown of a message, by `format` (contract `inbox-thread.md`). It
 * comes from a provider and, for the agent's buttons, from the model without
 * validation (research R7): the components read it field by field and never
 * trust its shape — hence `Record<string, unknown>` and not a union.
 *
 * - `location`: `{name?, address?, map_url}` (`map_url` null without valid coordinates)
 * - `contacts`: `{contacts: [{name, phones: [str]}]}`
 * - `interactive_reply`: `{title}`
 * - `order`: `{items: [{product_id, quantity, price?, currency?}], total?: {amount, currency}}`
 * - `shared`, `story`: `{url?, caption?}`, `story` with `relation: "mention" | "reply"`
 * - `interactive`: `{body, header?, footer?, options: [str], cta?: {text, url}}`
 * - `template`: `{name, values: [{name?, value}]}` (a one-time code gives `values: []`)
 * - `unsupported`: `{what}`
 */
export type InboxDetails = Record<string, unknown>;

export type InboxThreadItem = {
  type: "message" | "event";
  id: string;
  at: string;
  direction: "inbound" | "outbound" | null;
  author: InboxAuthor | null;
  text: string | null;
  media: InboxMedia | null;
  delivery: "pending" | "sent" | "delivered" | "read" | "failed" | null;
  failure_reason: string | null;
  kind: string | null;
  detail: string | null;
  /** The customer deleted it on their side: there is nothing left to read. */
  unsent?: boolean;
  /** A comment on a post, not a direct message. */
  comment?: boolean;
  /** A stop word: the contact opted out of marketing and the agent did not answer. */
  opted_out?: boolean;
  // ── Spec 103: all optional, an API before it sends none of them ──────────
  format?: InboxFormat | null;
  details?: InboxDetails | null;
  quote?: InboxQuote | null;
  reactions?: InboxReaction[];
  no_reply_reason?: InboxNoReplyReason | null;
  edited?: boolean;
  /** The customer deleted it (`deleted_at` or `unsent`). */
  deleted?: boolean;
};

export type InboxCommentPost = { text: string | null; image_url: string | null; permalink: string | null };

export type InboxThread = { items: InboxThreadItem[]; next_before: string | null };
export type InboxSent = { id: string; at: string; delivery: string };
export type SavedReply = { id: string; title: string; body: string };
/**
 * Spec 064 (requisito 5.1): after how many hours without messages a conversation
 * the agent answers is resolved on its own — 24, 72, 168 or 720. `null` = never,
 * where it starts. (The list the screen offers lives in `components/inbox/inbox-model.ts`:
 * this module is server-only, and a client component may only take its types.)
 */
export type InboxSettings = { autoclose_hours: 24 | 72 | 168 | 720 | null };

/** Backend paths the BFF route handlers proxy. */
export const inboxStreamPath = "/console/lite/inbox/stream";
export const inboxMediaPath = (messageId: string) => `/console/lite/inbox/messages/${encodeURIComponent(messageId)}/media`;
export const inboxAvatarPath = (conversationId: string) => `/console/lite/inbox/conversations/${encodeURIComponent(conversationId)}/avatar`;
export const inboxAttachmentPath = (conversationId: string) =>
  `/console/lite/inbox/conversations/${encodeURIComponent(conversationId)}/attachments`;

const C = "/console/lite/inbox/conversations";

export function inboxApi(call: Call) {
  const enc = encodeURIComponent;
  const ifMatch = (version?: number) => (version === undefined ? undefined : { "If-Match": String(version) });
  return {
    inboxList: (p: { filter?: InboxFilter; q?: string; agent?: string; channel?: string; cursor?: string; limit?: number } = {}) =>
      call<InboxPage>(`${C}${q(p)}`),
    inboxCounts: () => call<InboxCounts>("/console/lite/inbox/counts"),
    inboxDetail: (id: string) => call<InboxDetail>(`${C}/${enc(id)}`),
    inboxThread: (id: string, p: { before?: string; limit?: number } = {}) =>
      call<InboxThread>(`${C}/${enc(id)}/messages${q(p)}`),
    inboxMarkRead: (id: string) => call<null>(`${C}/${enc(id)}/read`, { method: "POST" }),
    inboxMarkUnread: (id: string) => call<null>(`${C}/${enc(id)}/unread`, { method: "POST" }),
    inboxTakeOver: (id: string, version?: number) =>
      call<InboxDetail>(`${C}/${enc(id)}/takeover`, { method: "POST", headers: ifMatch(version) }),
    inboxGiveBack: (id: string, version?: number) =>
      call<InboxDetail>(`${C}/${enc(id)}/release`, { method: "POST", headers: ifMatch(version) }),
    inboxSend: (id: string, text: string, idempotencyKey?: string) =>
      call<InboxSent>(`${C}/${enc(id)}/messages`, {
        method: "POST",
        body: { text },
        ...(idempotencyKey ? { headers: { "Idempotency-Key": idempotencyKey } } : {}),
      }),
    inboxResolve: (id: string) => call<InboxDetail>(`${C}/${enc(id)}/resolve`, { method: "POST" }),
    inboxReopen: (id: string) => call<InboxDetail>(`${C}/${enc(id)}/reopen`, { method: "POST" }),
    inboxCommentPost: (id: string, messageId: string) =>
      call<InboxCommentPost | null>(`${C}/${enc(id)}/messages/${enc(messageId)}/post`),
    inboxClear: (id: string) => call<InboxDetail>(`${C}/${enc(id)}/clear`, { method: "POST" }),
    inboxArchive: (id: string) => call<null>(`${C}/${enc(id)}/archive`, { method: "POST" }),
    inboxSetTags: (id: string, tags: string[]) =>
      call<{ tags: string[] }>(`${C}/${enc(id)}/tags`, { method: "PUT", body: { tags } }),
    inboxSuggestedTags: () => call<{ tags: string[] }>("/console/lite/inbox/tags"),
    inboxSetNote: (id: string, body: string) =>
      call<{ body: string; updated_at: string | null }>(`${C}/${enc(id)}/note`, { method: "PUT", body: { body } }),
    inboxSettings: () => call<InboxSettings>("/console/lite/inbox/settings"),
    inboxPatchSettings: (body: InboxSettings) =>
      call<InboxSettings>("/console/lite/inbox/settings", { method: "PATCH", body }),
    inboxReplies: () => call<SavedReply[]>("/console/lite/inbox/replies"),
    inboxCreateReply: (body: { title: string; body: string }) =>
      call<SavedReply>("/console/lite/inbox/replies", { method: "POST", body }),
    inboxEditReply: (id: string, body: { title?: string; body?: string }) =>
      call<SavedReply>(`/console/lite/inbox/replies/${enc(id)}`, { method: "PATCH", body }),
    inboxArchiveReply: (id: string) => call<null>(`/console/lite/inbox/replies/${enc(id)}`, { method: "DELETE" }),
  };
}
