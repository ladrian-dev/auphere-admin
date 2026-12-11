/**
 * Spec 040: the owner's signup link carries a token. The page must not keep it
 * in its address — Meta's SDK runs on that page and reads where it is — so the
 * link lands on a route that moves the token into this cookie and redirects
 * to the same page without it. httpOnly (no script reads it), limited to
 * `/connect`, one hour: enough to finish Meta's steps.
 *
 * No action deletes it once the link is used (2026-12-09, bug
 * enlace-del-dueno-no-existe-tras-conectar). An action that changes a cookie
 * makes Next paint the page again in its answer; with the token gone the page
 * said «Este enlace no existe» over «¡Listo!». It expires on its own, and a
 * reload says «Este enlace ya se usó» (040, 085 5.6). The calendar's page of
 * spec 097 does the same.
 */
export const OWNER_LINK_COOKIE = "nx_owner_link";
export const OWNER_LINK_MAX_AGE = 60 * 60;
export const TOKEN_SHAPE = /^[A-Za-z0-9_-]{16,128}$/;

/** Spec 085: Instagram and Messenger have their own owner page, `/connect/{kind}`. */
export const SOCIAL_LINK_KINDS = ["instagram", "messenger"] as const;
export type SocialLinkKind = (typeof SOCIAL_LINK_KINDS)[number];

export function isSocialLinkKind(kind: string): kind is SocialLinkKind {
  return (SOCIAL_LINK_KINDS as readonly string[]).includes(kind);
}

/**
 * Spec 085 (R8): one cookie per channel, so two links open in the same
 * browser — WhatsApp's and Instagram's — do not overwrite each other.
 * WhatsApp's keeps its name. Spec 097: a professional's calendar link has its
 * own too (`/connect/calendar`); it is not one of Meta's channels.
 */
export function ownerLinkCookie(channel: "whatsapp" | SocialLinkKind | "calendar"): string {
  return channel === "whatsapp" ? OWNER_LINK_COOKIE : `${OWNER_LINK_COOKIE}_${channel}`;
}
