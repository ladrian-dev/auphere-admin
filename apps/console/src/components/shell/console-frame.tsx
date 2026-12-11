import { cookies } from "next/headers";
import { cache } from "react";

import { CompanionLauncher } from "@/components/companion/companion-launcher";
import { ViewerKindProvider } from "@/components/error-boundary";
import { InboxAlerts } from "@/components/live/inbox-alerts";
import { LiveStreamProvider } from "@/components/live/live-stream";
import { QueryProvider } from "@/components/query-provider";
import { ConsoleShellV1 } from "@/components/shell/console-shell-v1";
import { ConsoleShellV2 } from "@/components/shell/console-shell-v2";
import { SupportProvider } from "@/components/support/support-context";
import { NAV_COLLAPSED, NAV_COOKIE, resolveConsoleVersion } from "@/components/shell/console-version";
import { getT } from "@/i18n/server";
import { backendFor, type ConsoleVersion } from "@/lib/backend";
import type { PartnerPrincipal, Principal } from "@/lib/principal";

/**
 * Spec 047 (R55.2): the frame this partner sees, from `GET /console/me`. One
 * call per request (React `cache`).
 *
 * Since migration 0204 every partner is on the new console, and the ones born
 * after it too (`born_on_new_console`): the old one is no longer an option. So
 * a failed or slow `/console/me` keeps the new frame, and the page inside says
 * its own error. It used to fall back to the old console, silently, which put
 * a partner in screens and links of a console it had left (AU-8, 2026-12-07).
 * Only an explicit `v1` from the API still draws it.
 */
const consoleVersionOf = cache(async (principal: PartnerPrincipal): Promise<ConsoleVersion> => {
  try {
    return resolveConsoleVersion(await backendFor(principal).me());
  } catch {
    return "v2";
  }
});

/**
 * The console's frame around a screen — its menu, its bar and its bell — for
 * whoever is signed in. Spec 047 (T004): a partner with the new console
 * activated gets `ConsoleShellV2`; every other partner, and every client person
 * (spec 030), gets today's (`ConsoleShellV1`), unchanged.
 *
 * Spec 056 (14.2) takes it out of `(console)/layout.tsx` so the 404 of a route
 * that does not exist (`app/not-found.tsx`, outside the route groups) is drawn
 * inside the same console, with its menu.
 *
 * Spec 082: both frames sit inside one query cache per tab (`QueryProvider`).
 */
/** Spec 087 (R15): the build a ticket names. Vercel sets it; empty in local. */
function buildSha(): string | null {
  return (process.env.VERCEL_GIT_COMMIT_SHA ?? "").slice(0, 7) || null;
}

export async function ConsoleFrame({ principal, children }: { principal: Principal; children: React.ReactNode }) {
  const { t } = await getT(principal.locale);

  if (principal.kind === "partner" && (await consoleVersionOf(principal)) === "v2") {
    const collapsed = (await cookies()).get(NAV_COOKIE)?.value === NAV_COLLAPSED;
    return (
      <QueryProvider>
        {/* Spec 087: Soporte, only in a partner's console (D3). */}
        <SupportProvider userId={principal.userId} build={buildSha()} shell="v2">
        <ConsoleShellV2
          who={{ role: principal.role, modules: principal.modules }}
          user={{ name: principal.name, email: principal.email }}
          partnerName={principal.partnerName}
          defaultCollapsed={collapsed}
          // Spec 032: the Companion is a module Auphere switches on per partner.
          companion={principal.modules.includes("companion") ? <CompanionLauncher role={principal.role} userId={principal.userId} aboveTabbar /> : null}
        >
          {/* Spec 056 (10.1): the new frame is a partner's. */}
          <ViewerKindProvider kind="partner">{children}</ViewerKindProvider>
        </ConsoleShellV2>
        </SupportProvider>
      </QueryProvider>
    );
  }

  // Spec 082: one live line per tab for a client person with the Inbox or
  // Reservas (R3.11); the sound and the count in the title only with the Inbox.
  const client = principal.kind === "client";
  const inbox = client && principal.modules.includes("inbox");
  const live = inbox || (client && principal.modules.includes("reservas"));
  return (
    <QueryProvider>
      <LiveStreamProvider enabled={live}>
        {inbox ? <InboxAlerts /> : null}
        {principal.kind === "partner" ? (
          // Spec 087: Soporte for a partner on today's console too; never for a client's person (D3).
          <SupportProvider userId={principal.userId} build={buildSha()} shell="v1">
            <ConsoleShellV1 principal={principal} skipLabel={t("shell.skip")}>
              {children}
            </ConsoleShellV1>
          </SupportProvider>
        ) : (
          <ConsoleShellV1 principal={principal} skipLabel={t("shell.skip")}>
            {children}
          </ConsoleShellV1>
        )}
      </LiveStreamProvider>
    </QueryProvider>
  );
}
