import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import { headers } from "next/headers";

import { ThemeProvider, Toaster, UiCopyProvider } from "@nexus/ui";

import { SessionExpiryNotice } from "@/components/shell/session-expiry-notice";
import { TabGuard } from "@/components/shell/tab-guard";
import { LocaleProvider } from "@/i18n/client";
import { t } from "@/i18n/messages";
import { getLocale } from "@/i18n/server";
import { resolvePrincipal } from "@/lib/principal";
import { tabAccount } from "@/lib/tab-account";

import "./globals.css";

// Spec 068: la consola de partners habla con la letra de la marca, Helvena
// (owner, 2026-11-20: «solo Helvena, nunca Inter», de 400 a 600). Es el archivo
// variable que ya viajaba en `public/fonts`; `next/font/local` lo precarga y
// ajusta la letra de reserva para que nada salte al llegar. El Super Admin
// sigue en Inter: esto es solo de la consola.
const helvena = localFont({
  src: "../../public/fonts/Helvena-Variable.woff2",
  variable: "--font-helvena",
  weight: "400 600",
  display: "swap",
  adjustFontFallback: "Arial",
  fallback: ["-apple-system", "BlinkMacSystemFont", "Segoe UI", "Roboto", "system-ui", "sans-serif"],
});

export const metadata: Metadata = {
  title: { default: "Consola · Auphere", template: "%s · Consola Auphere" },
  description: "Consola de partners de Auphere.",
  applicationName: "Auphere Console",
  robots: { index: false, follow: false },
  manifest: "/site.webmanifest",
  // The mark on Auphere's dark green, edge to edge (no rounded corners: they
    // read as white on a light tab bar). SVG where supported, PNG/ICO elsewhere.
  // The 16/32 px files draw the strokes thicker so the mark reads that small.
  icons: {
    icon: [
      { url: "/icon.svg", type: "image/svg+xml" },
      { url: "/favicon.ico", sizes: "any" },
      { url: "/favicon-16x16.png", type: "image/png", sizes: "16x16" },
      { url: "/favicon-32x32.png", type: "image/png", sizes: "32x32" },
    ],
    apple: [{ url: "/apple-touch-icon.png", sizes: "180x180" }],
  },
};

export const viewport: Viewport = {
  // The <meta name="theme-color"> tag cannot reference a CSS variable; these
  // are --color-anti-flash and --color-dark-green from @nexus/ui tokens.
  themeColor: [
    // eslint-disable-next-line nexus-ui/no-raw-colors
    { media: "(prefers-color-scheme: light)", color: "oklch(0.971 0.006 185.3)" },
    // eslint-disable-next-line nexus-ui/no-raw-colors
    { media: "(prefers-color-scheme: dark)", color: "oklch(0.185 0.012 170)" },
  ],
  width: "device-width",
  initialScale: 1,
};

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  // Locale precedence: explicit cookie → account → Accept-Language. The
  // principal read is one API call, memoised per request by React.cache,
  // and shared with every page that calls requirePrincipal().
  const resolution = await resolvePrincipal().catch(() => null);
  const locale = await getLocale(resolution?.kind === "ok" ? resolution.principal.locale : undefined);
  const nonce = (await headers()).get("x-nonce") ?? undefined;
  // The design system's own words (Cancel, Close, Retry…) in the reader's
  // language. One object here instead of a label at every call site.
  const uiCopy = {
    confirm: t(locale, "ui.confirm"),
    cancel: t(locale, "ui.cancel"),
    close: t(locale, "ui.close"),
    more: t(locale, "ui.more"),
    loading: t(locale, "ui.loading"),
    retry: t(locale, "ui.retry"),
    nothingHere: t(locale, "ui.nothingHere"),
    toggleSidebar: t(locale, "ui.toggleSidebar"),
    notifications: t(locale, "ui.notifications"),
    typeToConfirm: t(locale, "ui.typeToConfirm"),
  };
  return (
    <html
      lang={locale}
      className={`${helvena.variable} h-full antialiased`}
      suppressHydrationWarning
    >
      <body className="min-h-full">
        <ThemeProvider nonce={nonce}>
          <UiCopyProvider copy={uiCopy}>
          <LocaleProvider locale={locale}>
            {children}
            {/* Como el prototipo: el aviso sube abajo, en el centro, en vidrio; el tono lo dice su icono. */}
            <Toaster position="bottom-center" closeButton />
            {/* Spec 056 (15.1): el último día de la sesión se avisa una vez. */}
            {resolution?.kind === "ok" ? <SessionExpiryNotice expiresAt={resolution.principal.sessionExpiresAt ?? null} /> : null}
            {/* AU-5: a tab drawn for another account, or by an older build, says so. Not when the API could not say who is in. */}
            {resolution ? <TabGuard account={tabAccount(resolution)} /> : null}
          </LocaleProvider>
          </UiCopyProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
