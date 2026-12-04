import type { Call } from "../backend";
import { q } from "../backend";

/**
 * Carril de Soporte (spec 087, `contracts/support-api.md` § Consola): abrir un
 * ticket, la lista y el detalle del equipo, responder, las tres transiciones
 * del partner, lo leído y lo no leído.
 *
 * El partner, la persona y el rol salen de la sesión: ningún cuerpo los lleva.
 * Las imágenes no viajan por aquí: cada una se sube sola por el route handler
 * `app/api/support/uploads` (Vercel corta a 4,5 MB) y aquí solo van sus ids.
 * Un ticket que no se alcanza (de otro partner, interno u oculto) es el mismo
 * 404 `Unknown ticket` que uno que no existe.
 */

export type TicketKind = "bug" | "idea" | "question" | "task";
export type TicketImpact = "blocking" | "not_blocking";
/** Como los ve el partner: `blocked` nunca llega (sale como `in_progress`). */
export type PartnerTicketStatus =
  | "new"
  | "in_progress"
  | "waiting_on_partner"
  | "resolved"
  | "closed"
  | "under_review"
  | "planned"
  | "shipped"
  | "declined";

export type TicketContext = {
  path?: string | null;
  shell?: "v1" | "v2" | null;
  build?: string | null;
  browser?: string | null;
  viewport?: string | null;
  language?: string | null;
  timezone?: string | null;
  client_ref?: string | null;
  failed_request_ids?: string[];
};

export type OpenTicketBody = {
  kind: "bug" | "idea" | "question";
  title: string;
  body: string;
  impact: TicketImpact | null;
  client_ref: string | null;
  upload_ids: string[];
  related_ref: string | null;
  context: TicketContext;
};

export type TicketOpened = {
  ticket_ref: string;
  kind: TicketKind;
  status: PartnerTicketStatus;
  category: string | null;
  topic: string;
  sla: string;
  opened_at: string;
};

export type SupportUpload = {
  id: string;
  content_type: string;
  size_bytes: number;
  width: number;
  height: number;
  filename: string;
};

export type TicketOpener = { kind: "person" | "companion" | "auphere"; name: string | null; is_me: boolean };

export type TicketListItem = {
  ticket_ref: string;
  title: string;
  kind: TicketKind;
  status: PartnerTicketStatus;
  client_ref: string | null;
  client_name: string | null;
  opened_by: TicketOpener;
  last_activity_at: string;
  last_activity: { kind: "reply" | "status" | "open"; by_name: string | null; is_me?: boolean };
  unread: boolean;
};

export type TicketList = { items: TicketListItem[]; counts: { open: number; resolved: number } };

export type TicketAttachment = {
  id: string;
  filename: string;
  content_type: string;
  width: number;
  height: number;
  available: boolean;
};

export type TicketTimelineItem =
  | {
      type: "message";
      id: string;
      author_kind: "partner" | "operator" | "system";
      author_name: string;
      is_me: boolean;
      body: string;
      created_at: string;
      attachments: TicketAttachment[];
    }
  | {
      type: "event";
      kind: "open" | "status" | "reminder" | "link";
      from_status: PartnerTicketStatus | null;
      to_status: PartnerTicketStatus | null;
      actor_name: string | null;
      created_at: string;
    };

export type TicketDetail = {
  ticket_ref: string;
  title: string;
  body: string;
  kind: TicketKind;
  impact: TicketImpact | null;
  status: PartnerTicketStatus;
  client_ref: string | null;
  client_name: string | null;
  opened_by: TicketOpener;
  opened_at: string;
  context: TicketContext & { role?: string | null };
  related: { ticket_ref: string; title: string } | null;
  related_from: { ticket_ref: string; title: string }[];
  shipped_url: string | null;
  auto_close_on: string | null;
  attachments: TicketAttachment[];
  timeline: TicketTimelineItem[];
  can_reply: boolean;
  can_resolve: boolean;
  can_close: boolean;
  can_reopen: boolean;
};

export type TicketTransition = "resolve" | "close" | "reopen";

export const SUPPORT_UPLOADS_PATH = "/console/support/uploads";
export const supportAttachmentPath = (id: string) => `/console/support/attachments/${encodeURIComponent(id)}`;

export function supportApi(call: Call) {
  const enc = encodeURIComponent;
  const one = (ref: string) => `/console/support/tickets/${enc(ref)}`;
  return {
    openTicket: (body: OpenTicketBody) =>
      call<TicketOpened>("/console/support/tickets", { method: "POST", body }),
    discardUpload: (id: string) =>
      call<null>(`/console/support/uploads/${enc(id)}`, { method: "DELETE" }),
    listTickets: (filters: { state: "open" | "resolved"; q?: string }) =>
      call<TicketList>(`/console/support/tickets${q({ state: filters.state, q: filters.q })}`),
    getTicket: (ref: string) => call<TicketDetail>(one(ref)),
    replyTicket: (ref: string, body: { body: string; upload_ids: string[] }) =>
      call<TicketTimelineItem>(`${one(ref)}/messages`, { method: "POST", body }),
    transitionTicket: (ref: string, action: TicketTransition) =>
      call<TicketDetail>(`${one(ref)}/transitions`, { method: "POST", body: { action } }),
    markTicketRead: (ref: string) => call<null>(`${one(ref)}/read`, { method: "POST" }),
    supportUnread: () => call<{ tickets: number }>("/console/support/unread"),
  };
}
