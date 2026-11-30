import * as React from "react";

/**
 * The sign-in page, and back to this very Reservas, query included (the login
 * page takes a same-origin `from`). The same address for the redirect, the
 * notice and a dialog's link. Only in the browser.
 */
export function signInHref(): string {
  return `/login?from=${encodeURIComponent(`${window.location.pathname}${window.location.search}`)}`;
}

/**
 * Something is open on top of the agenda — a dialog, a sheet, a confirmation —
 * whatever state holds it: leaving now would lose what is typed there.
 */
function somethingOpen(): boolean {
  return document.querySelector('[role="dialog"], [role="alertdialog"]') !== null;
}

/** Dialogs and sheets are portals in `body`: any of them opening or closing changes it. */
function watchBody(onChange: () => void): () => void {
  const observer = new MutationObserver(onChange);
  observer.observe(document.body, { childList: true, subtree: true });
  return () => observer.disconnect();
}

const quiet = () => () => undefined;
const nothing = () => false;

/**
 * Whether something is open on top, kept current while `watch` holds (only
 * while the session is expired: the rest of the time it looks at nothing).
 */
export function useSomethingOpen(watch: boolean): boolean {
  return React.useSyncExternalStore(watch ? watchBody : quiet, watch ? somethingOpen : nothing, nothing);
}
