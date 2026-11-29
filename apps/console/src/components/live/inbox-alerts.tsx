"use client";

import * as React from "react";

import { useInboxUnread } from "@/components/shell/use-inbox-unread";

import { RING_GAP_MS, armChime, canChime, playChime, soundOn } from "./chime";
import { useLiveStream } from "./live-stream";
import { createTabSync } from "./tab-sync";
import { useTitleCount } from "./title-count";

/** The conversation this tab has open, with the tab in front; `null` when none (R3.2). */
export function openHere(): string | null {
  if (document.visibilityState !== "visible") return null;
  if (window.location.pathname !== "/inbox") return null;
  return new URLSearchParams(window.location.search).get("c") || null;
}

/** The person has this very conversation open, and the tab in front (R3.2). */
export function isOpenAndVisible(conversationId: string): boolean {
  return openHere() === conversationId;
}

/**
 * The Inbox tells, wherever the person is in the console (spec 082, Historia 3):
 * a short sound for each message from a customer (R3.1), not for the one open
 * and in front (R3.2), at most once every 3 s (R3.3), unless switched off
 * (R3.4); and the unread count at the head of the tab's title (R3.6). Mounted
 * only for a client person with the Inbox: without it there is no sound, no
 * count and no number in the title (§V).
 *
 * Spec 086 (UI-4): with several tabs open, a message sounds in one of them
 * only, and in none while some tab has its conversation open and visible; the
 * 3 s between sounds count across tabs (`tab-sync.ts`).
 */
export function InboxAlerts() {
  const unread = useInboxUnread(true);
  useTitleCount(unread);
  const { subscribe } = useLiveStream();

  React.useEffect(() => armChime(), []);
  React.useEffect(() => {
    const tabs = createTabSync(openHere);
    const off = subscribe((e) => {
      if (e.name !== "message.new" || e.data.direction !== "inbound") return;
      // A tab that cannot sound yet (never touched, R3.5) leaves the message to the others.
      if (!soundOn() || !canChime()) return;
      const id = typeof e.data.conversation_id === "string" ? e.data.conversation_id : "";
      if (id && (isOpenAndVisible(id) || tabs.openElsewhere(id))) return;
      if (Date.now() - tabs.lastRing() < RING_GAP_MS) return;
      const message = typeof e.data.message_id === "string" ? e.data.message_id : "";
      tabs.claim(message, () => {
        // The claim can come back a moment later: a sound meanwhile still counts.
        const now = Date.now();
        if (now - tabs.lastRing() < RING_GAP_MS) return;
        // Before the first touch the browser does not let it sound: nothing is said (R3.5).
        if (playChime()) tabs.rang(now);
      });
    });
    return () => {
      off();
      tabs.stop();
    };
  }, [subscribe]);
  return null;
}
