/**
 * Leaves the page for the provider's authorization (spec 097, 8.2). In its own
 * module so the page's tests can stand in for it: jsdom does not navigate.
 */
export function goTo(url: string): void {
  window.location.assign(url);
}
