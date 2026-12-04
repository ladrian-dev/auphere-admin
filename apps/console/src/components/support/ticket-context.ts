"use client";

import type { TicketContext } from "@/lib/backend/support";
import { recentFailedRequests } from "@/lib/failed-requests";

/**
 * Spec 087 (1.8, research R10): what the console attaches to a ticket about
 * where the partner was. The role, the person and the partner are **not** here:
 * the API takes them from the session. Shown to the partner before sending.
 */

/** «Chrome 142 en macOS», from the user agent. Good enough to reproduce, never trusted. */
export function describeBrowser(ua: string, locale: "es" | "en" = "es"): string {
  const browser =
    /Edg\/(\d+)/.exec(ua)?.[1] != null
      ? `Edge ${/Edg\/(\d+)/.exec(ua)![1]}`
      : /Firefox\/(\d+)/.exec(ua)?.[1] != null
        ? `Firefox ${/Firefox\/(\d+)/.exec(ua)![1]}`
        : /Chrome\/(\d+)/.exec(ua)?.[1] != null
          ? `Chrome ${/Chrome\/(\d+)/.exec(ua)![1]}`
          : /Version\/(\d+)[\d.]* .*Safari/.exec(ua)?.[1] != null
            ? `Safari ${/Version\/(\d+)/.exec(ua)![1]}`
            : "?";
  const os = /iPhone|iPad/.test(ua)
    ? "iOS"
    : /Android/.test(ua)
      ? "Android"
      : /Mac OS X/.test(ua)
        ? "macOS"
        : /Windows/.test(ua)
          ? "Windows"
          : /Linux/.test(ua)
            ? "Linux"
            : "?";
  return `${browser} ${locale === "es" ? "en" : "on"} ${os}`.slice(0, 120);
}

/** The client a console path is about (`/clients/<ref>/…`), if any. */
export function clientOfPath(path: string): string | null {
  const match = /^\/clients\/([^/?#]+)/.exec(path);
  if (!match || match[1] === "new") return null;
  try {
    return decodeURIComponent(match[1]!).slice(0, 255);
  } catch {
    return null;
  }
}

export function buildTicketContext(input: {
  path: string;
  shell: "v1" | "v2";
  build: string | null;
  locale: "es" | "en";
}): TicketContext {
  const nav = typeof navigator === "undefined" ? null : navigator;
  const win = typeof window === "undefined" ? null : window;
  let timezone: string | null = null;
  try {
    timezone = Intl.DateTimeFormat().resolvedOptions().timeZone.slice(0, 64) || null;
  } catch {
    timezone = null;
  }
  return {
    path: input.path.slice(0, 300),
    shell: input.shell,
    build: input.build ? input.build.slice(0, 40) : null,
    browser: nav ? describeBrowser(nav.userAgent, input.locale) : null,
    viewport: win ? `${win.innerWidth}x${win.innerHeight}` : null,
    language: nav?.language?.slice(0, 16) ?? null,
    timezone,
    client_ref: clientOfPath(input.path),
    failed_request_ids: recentFailedRequests(),
  };
}
