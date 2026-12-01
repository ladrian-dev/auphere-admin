import { SidebarInset, SidebarProvider, SidebarTrigger } from "@nexus/ui";
import { Suspense } from "react";

import { AppSidebar } from "@/components/shell/app-sidebar";
import { AdminCommandPalette } from "@/components/shell/command-palette";
import { PermissionDeniedNotice } from "@/components/shell/permission-denied-notice";
import { TopBarBreadcrumbs } from "@/components/shell/top-bar-breadcrumbs";
import { backend } from "@/lib/backend";
import { requirePageOperator } from "@/lib/session";

/**
 * Spec 031: the operator panel's shell, the same frame as the console — the
 * shell measures the window, the bar and the sidebar stay put and only the
 * content scrolls.
 */
export default async function DashboardLayout({ children }: { children: React.ReactNode }) {
  const operator = await requirePageOperator("read");
  // Spec 087 (6.5): new and unassigned tickets next to their entry — with no
  // internal e-mail (D6), this number is how the team hears of one. A failed
  // read shows no count rather than a wrong one.
  const newTickets = await backend
    .ticketCounts(operator.id)
    .then((counts) => counts?.nav ?? 0)
    .catch(() => 0);

  return (
    <SidebarProvider defaultOpen className="h-svh min-h-0 overflow-hidden">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-sm focus:bg-primary focus:px-3 focus:py-2 focus:text-primary-foreground"
      >
        Saltar al contenido
      </a>
      <AppSidebar
        user={{ name: operator.display_name ?? operator.email, email: operator.email, role: operator.role }}
        badges={{ "/tickets": newTickets }}
      />
      <SidebarInset className="min-h-0 overflow-hidden bg-sidebar">
        <header className="flex h-12 shrink-0 items-center gap-2 px-4">
          <SidebarTrigger className="-ml-1" />
          {/* Spec 035: the one breadcrumb of the panel — pages no longer repeat it. */}
          <div className="flex min-w-0 flex-1 items-center">
            <TopBarBreadcrumbs />
          </div>
          <AdminCommandPalette />
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto rounded-md border border-border bg-card">
          <main
            id="main"
            tabIndex={-1}
            className="mx-auto flex w-full max-w-[1400px] min-w-0 flex-col gap-6 px-4 py-6 outline-none md:px-8 md:py-8"
          >
            {/* Spec 079, 2.2: useSearchParams needs a Suspense boundary to keep the shell static. */}
            <Suspense fallback={null}>
              <PermissionDeniedNotice />
            </Suspense>
            {children}
          </main>
        </div>
      </SidebarInset>
    </SidebarProvider>
  );
}
