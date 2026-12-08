"use client";

import { Headset, Languages, LogOut, Moon, Smartphone, Sun } from "lucide-react";
import { useRouter } from "next/navigation";
import { toast } from "sonner";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  useTheme,
} from "@nexus/ui";

import { useLocale, useT } from "@/i18n/client";
import { roleKey } from "@/i18n/messages";
import { signOutAction } from "@/lib/auth-actions";
import { settleAction } from "@/lib/settle-action";
import type { SidebarWho } from "./app-sidebar";

type Props = { user: { name: string; email: string }; who: SidebarWho; partnerName: string; partnerSlug: string; collapsed: boolean };

export function UserMenu({ user, who, partnerName, collapsed }: Props) {
  // Spec 030: under the name, the role for a partner member and the business
  // for a client user — that is what tells them apart at a glance.
  const subtitle = who.kind === "client" ? who.clientName : null;
  const t = useT();
  const locale = useLocale();
  const router = useRouter();
  const { theme, setTheme } = useTheme();
  const initials = (user.name || user.email).slice(0, 2).toUpperCase();

  async function switchLocale(next: "es" | "en") {
    document.cookie = `nexus-console.locale=${next}; path=/; max-age=31536000; samesite=lax`;
    router.refresh();
  }

  return (
    <DropdownMenu>
      {/* Base UI: nesting SidebarMenuButton inside the trigger crashes (both use useRender);
          the sidebar-button styles are inlined on the trigger. */}
      <DropdownMenuTrigger
        aria-label={user.email}
        className={[
          "group/menu-button flex w-full items-center gap-2 overflow-hidden rounded-sm text-left text-sm outline-none ring-sidebar-ring",
          "transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-2",
          "data-[popup-open]:bg-sidebar-accent data-[popup-open]:text-sidebar-accent-foreground",
          "h-10 px-1 py-1",
        ].join(" ")}
      >
        <span className="grid size-6 shrink-0 place-items-center rounded-sm bg-accent text-xs font-semibold text-accent-foreground" aria-hidden="true">
          {initials}
        </span>
        {/* Same layout collapsed or not: the name fades while the panel
            narrows and clips it, so nothing jumps (owner, 2026-10-03). */}
        <span
          aria-hidden={collapsed || undefined}
          className={`flex min-w-0 flex-col transition-opacity duration-300 ease-(--ease-in-out) motion-reduce:transition-none ${collapsed ? "opacity-0" : ""}`}
        >
          <span className="truncate text-sm font-medium">{user.name || user.email}</span>
          <span className="truncate text-xs text-muted-foreground">
            {who.kind === "client" ? subtitle : t(roleKey(who.role))}
          </span>
        </span>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" side="top" className="w-56">
        <DropdownMenuGroup>
          <DropdownMenuLabel className="truncate font-normal">
            <span className="block truncate text-sm font-medium">{user.name}</span>
            <span className="block truncate font-mono text-xs text-muted-foreground">{user.email}</span>
            {who.kind === "client" ? (
              <span className="mt-1 block truncate text-xs text-muted-foreground" title={who.clientName}>
                {t("shell.business")}: {who.clientName}
              </span>
            ) : (
              <span className="mt-1 block truncate text-xs text-muted-foreground" title={partnerName}>
                {t("shell.partner")}: {partnerName}
              </span>
            )}
          </DropdownMenuLabel>
          {who.kind === "client" ? (
            <>
              {/* Spec 031 (R7.3): where a client person sees and signs out their phones. */}
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={() => router.push("/account/phones")}>
                <Smartphone /> {t("lite.phones.menu")}
              </DropdownMenuItem>
            </>
          ) : (
            <>
              {/* Spec 087 (1.1): Soporte, for a partner's person only (D3). */}
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={() => router.push("/soporte")}>
                <Headset /> {t("support.menu")}
              </DropdownMenuItem>
            </>
          )}
          <DropdownMenuSeparator />
          <DropdownMenuLabel>{t("shell.theme")}</DropdownMenuLabel>
          <DropdownMenuItem onClick={() => setTheme("light")} data-checked={theme === "light" || undefined}>
            <Sun /> {t("shell.theme.light")}
          </DropdownMenuItem>
          <DropdownMenuItem onClick={() => setTheme("dark")} data-checked={theme === "dark" || undefined}>
            <Moon /> {t("shell.theme.dark")}
          </DropdownMenuItem>
          <DropdownMenuItem onClick={() => setTheme("system")}>{t("shell.theme.system")}</DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuLabel>{t("shell.language")}</DropdownMenuLabel>
          <DropdownMenuItem onClick={() => switchLocale(locale === "es" ? "en" : "es")}>
            <Languages /> {locale === "es" ? "English" : "Español"}
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            variant="destructive"
            onClick={async () => {
              // Sin respuesta, la cookie sigue ahí: no se finge que la sesión terminó (AU-5).
              const res = await settleAction(signOutAction());
              if (!res.ok) {
                toast.error(t("common.error.backend"));
                return;
              }
              router.replace("/login");
              router.refresh();
            }}
          >
            <LogOut /> {t("shell.signOut")}
          </DropdownMenuItem>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
