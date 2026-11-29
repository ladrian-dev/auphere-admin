import type { Call } from "../backend";

/**
 * Spec 086 (R6, contract §1–§2): the client's contacts, a piece of the client
 * and not of Reservas. The same search serves the client field of Reservas
 * today and the Contacts tab tomorrow. Only a client person with the `inbox`
 * module reaches it; the API takes the client from the verified person and
 * runs it under its RLS, so no client reference travels.
 */
export type ContactSummary = {
  id: string;
  name: string;
  /** Digits with their country code and without `+` («34600111222»), or `null`. */
  phone: string | null;
  /** The @username of Instagram or WhatsApp, without the `@`, or `null`. */
  username: string | null;
  /** The channels it has written from; empty when it has never written. */
  channels: string[];
  last_activity_at: string | null;
  has_avatar: boolean;
};

export type ContactsPage = { items: ContactSummary[] };

const C = "/console/lite/contacts";

export function contactsApi(call: Call) {
  const enc = encodeURIComponent;
  return {
    /** `q`: 2 to 80 characters (422 otherwise). The most recent activity first, 8 by default. */
    searchContacts: (q: string, limit?: number) =>
      call<ContactsPage>(`${C}?${new URLSearchParams({ q, ...(limit ? { limit: String(limit) } : {}) }).toString()}`),
    /** One contact; 404 when it does not exist or is not the client's (the same answer). */
    getContact: (id: string) => call<ContactSummary>(`${C}/${enc(id)}`),
  };
}
