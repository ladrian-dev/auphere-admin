"use client";

import { unstable_isUnrecognizedActionError } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";

import { useT } from "@/i18n/client";
import { reloadPage } from "@/lib/reload-page";

/**
 * Keeps an open tab honest about two things that change under it (AU-5,
 * 2026-12-07). Mounted once, in the root layout.
 *
 * **Which account.** The session cookie is one per browser. Signing in as
 * someone else in another tab changes it for every tab, but an open tab keeps
 * the frame it drew: the sidebar said one person while every page it opened
 * already belonged to the other, and the old pages fell into errors that
 * «Reintentar» could not fix. Each full load writes who it was drawn for
 * (`account`, a hash of the kind, user and membership, never an id) to
 * `localStorage`. Another tab that sees a different value, when it changes
 * (`storage`) or when it comes back to the front (`visibilitychange`, for a tab
 * that was asleep), reloads, and the server draws it for whoever is signed in
 * now, or sends it to the sign-in.
 *
 * **Which build.** Skew Protection keeps an old tab working for 12 hours after
 * a deploy. Older than that, its Server Actions no longer exist and Next throws
 * `UnrecognizedActionError`. Nothing can retry that: the tab says there is a new
 * version and offers to reload, once. `reportIfStaleBuild` lets code that
 * catches its own errors (the inbox's reconnect) say it too.
 */

const ACCOUNT_KEY = "nexus-console.account";
const STALE_EVENT = "nexus-console:stale-build";

/** `true`, and the tab offers to reload, when `error` comes from an older deployment. */
export function reportIfStaleBuild(error: unknown): boolean {
  if (!unstable_isUnrecognizedActionError(error)) return false;
  window.dispatchEvent(new Event(STALE_EVENT));
  return true;
}

function readAccount(): string | null {
  try {
    return window.localStorage.getItem(ACCOUNT_KEY);
  } catch {
    return null;
  }
}

export function TabGuard({ account }: { account: string }) {
  const t = useT();
  const text = t("shell.staleBuild");
  const action = t("shell.staleBuild.reload");

  React.useEffect(() => {
    try {
      window.localStorage.setItem(ACCOUNT_KEY, account);
    } catch {
      // A private window or blocked storage: nothing to compare with, the tab works as before.
      return;
    }
    const reloadIfAnother = () => {
      const now = readAccount();
      if (now !== null && now !== account) reloadPage();
    };
    const onStorage = (e: StorageEvent) => {
      if (e.key === ACCOUNT_KEY) reloadIfAnother();
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") reloadIfAnother();
    };
    window.addEventListener("storage", onStorage);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.removeEventListener("storage", onStorage);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [account]);

  React.useEffect(() => {
    const offer = () =>
      toast(text, {
        id: STALE_EVENT,
        duration: Number.POSITIVE_INFINITY,
        action: { label: action, onClick: reloadPage },
      });
    const onRejection = (e: PromiseRejectionEvent) => {
      if (unstable_isUnrecognizedActionError(e.reason)) offer();
    };
    window.addEventListener(STALE_EVENT, offer);
    window.addEventListener("unhandledrejection", onRejection);
    return () => {
      window.removeEventListener(STALE_EVENT, offer);
      window.removeEventListener("unhandledrejection", onRejection);
    };
  }, [text, action]);

  return null;
}
