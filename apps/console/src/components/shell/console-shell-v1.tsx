import { SidebarInset, SidebarProvider, SidebarTrigger } from "@nexus/ui";

import { CompanionLauncher } from "@/components/companion/companion-launcher";
import { ViewerKindProvider } from "@/components/error-boundary";
import { AppSidebar } from "@/components/shell/app-sidebar";
import { ConsoleCommandPalette } from "@/components/shell/console-command-palette";
import { LiteNotificationsBell } from "@/components/shell/lite-notifications-bell";
import { LiteSearch } from "@/components/shell/lite-search";
import { NotificationsBell } from "@/components/shell/notifications-bell";
import { SupportButton } from "@/components/support/support-button";
import type { Principal } from "@/lib/principal";

/**
 * La consola de hoy (CP-07, spec 030): el marco que ven los partners sin la
 * consola nueva activada y las personas de cliente. Spec 047 (R55.2) lo saca
 * de `layout.tsx` tal cual, sin cambiar nada, para que el `layout` elija entre
 * este y el nuevo (`console-shell-v2.tsx`).
 */
export function ConsoleShellV1({ principal, skipLabel, children }: { principal: Principal; skipLabel: string; children: React.ReactNode }) {
  // Spec 030: the same shell for both kinds of person. A client user gets its
  // client's modules, the Beta badge with its own hint (spec 045) and its own
  // bell; no Companion, no partner search.
  const who =
    principal.kind === "client"
      ? { kind: "client" as const, modules: principal.modules, clientName: principal.clientName }
      : { kind: "partner" as const, role: principal.role, modules: principal.modules };
  return (
    // El shell mide exactamente la ventana. Sin esto, el inset medía la
    // ventana entera **más** sus 8 px de margen arriba y abajo, y esos 16 px
    // de scroll movían todo el marco, barra incluida.
    <SidebarProvider defaultOpen className="h-svh min-h-0 overflow-hidden">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-sm focus:bg-primary focus:px-3 focus:py-2 focus:text-primary-foreground"
      >
        {skipLabel}
      </a>
      <AppSidebar
        who={who}
        partnerName={principal.partnerName}
        partnerSlug={principal.partnerSlug}
        user={{ name: principal.name, email: principal.email }}
      />
      {/* El shell mide la ventana, no la página: la barra superior y el
          lateral se quedan quietos y **solo el contenido** hace scroll. Con
          `sticky` sobre el scroll del documento la barra se iba con el
          contenido, y además un panel blanco que sube por detrás de la barra
          rompe el marco justo donde tiene que verse. */}
      <SidebarInset className="min-h-0 overflow-hidden bg-sidebar">
        <header className="flex h-12 shrink-0 items-center gap-2 px-4">
          {/* The toggle on the left of the bar (owner, 2026-09-24); the partner
              name lives in the user menu. The rest is global: search (⌘K) and
              the notifications bell (CP-07 / CP-29). */}
          <SidebarTrigger className="-ml-1" />
          <div className="flex-1" />
          {principal.kind === "partner" ? (
            <>
              <ConsoleCommandPalette role={principal.role} modules={principal.modules} />
              <SupportButton />
              <NotificationsBell initialUnread={null} />
            </>
          ) : (
            <>
              <LiteSearch modules={principal.modules} />
              <LiteNotificationsBell modules={principal.modules} />
            </>
          )}
        </header>
        {/* El contenido, en blanco, enmarcado por el color del lateral y de
            la barra —que ahora comparten tono y se leen como una sola pieza—.
            Es también el único contenedor que scrollea. */}
        <div className="min-h-0 flex-1 overflow-y-auto rounded-md border border-border bg-card">
          <main
            id="main"
            tabIndex={-1}
            className="mx-auto flex w-full max-w-[1400px] min-w-0 flex-col gap-6 px-4 py-6 outline-none md:px-8 md:py-8"
          >
            {/* Spec 056 (10.1): a screen that fails knows who looks, and never shows a client the error's text. */}
            <ViewerKindProvider kind={who.kind}>{children}</ViewerKindProvider>
          </main>
        </div>
        {/* The Companion (CO-03): present across the console, never under
            `(auth)`. It is mounted here rather than per page so the drawer
            survives navigation — a run keeps going while the user moves
            around, which is the whole point of the durable run log. */}
        {/* Spec 032: the Companion is a module Auphere switches on per partner. */}
        {principal.kind === "partner" && principal.modules.includes("companion") ? (
          <CompanionLauncher role={principal.role} userId={principal.userId} />
        ) : null}
      </SidebarInset>
    </SidebarProvider>
  );
}
