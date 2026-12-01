"use client";

import { useSyncExternalStore } from "react";

/**
 * Spec 087 (1.7): the draft of «Nuevo ticket» survives closing the dialog and
 * moving around the console, until it is sent or discarded. A module store so
 * it outlives the dialog; the text also goes to `localStorage`, per person, so
 * it survives a reload. Images stay in memory: their upload is already waiting
 * on the server and dies there after 24 h.
 *
 * Every storage access is guarded: a private window just means the text does
 * not survive a reload.
 */

export type DraftKind = "bug" | "idea" | "question";
export type DraftImpact = "blocking" | "not_blocking";

export type DraftImage = {
  localId: string;
  name: string;
  previewUrl: string;
  /** Where it came from: a capture is masked by the console, the rest are not (3.8). */
  source: "paste" | "file" | "capture";
  status: "uploading" | "ready" | "error";
  uploadId?: string;
  error?: "type" | "too_large" | "failed";
  /** The normalised image, kept to open it in the editor. */
  blob?: Blob;
};

export type Draft = {
  kind: DraftKind;
  title: string;
  body: string;
  clientRef: string | null;
  impact: DraftImpact;
  relatedRef: string | null;
  images: DraftImage[];
};

const EMPTY: Draft = { kind: "bug", title: "", body: "", clientRef: null, impact: "not_blocking", relatedRef: null, images: [] };
const PREFIX = "nexus-console.support-draft:";

let owner: string | null = null;
let state: Draft = EMPTY;
const listeners = new Set<() => void>();

function key(): string | null {
  return owner ? `${PREFIX}${owner}` : null;
}

function persist(draft: Draft): void {
  const k = key();
  if (!k) return;
  try {
    const text = {
      kind: draft.kind,
      title: draft.title,
      body: draft.body,
      clientRef: draft.clientRef,
      impact: draft.impact,
      relatedRef: draft.relatedRef,
    };
    const empty = !text.title && !text.body;
    if (empty) localStorage.removeItem(k);
    else localStorage.setItem(k, JSON.stringify(text));
  } catch {
    // Storage blocked: the draft lives until the tab closes.
  }
}

function restore(): Draft {
  const k = key();
  if (!k) return EMPTY;
  try {
    const raw = localStorage.getItem(k);
    if (!raw) return EMPTY;
    const parsed = JSON.parse(raw) as Partial<Draft>;
    return {
      ...EMPTY,
      kind: parsed.kind === "idea" || parsed.kind === "question" ? parsed.kind : "bug",
      title: typeof parsed.title === "string" ? parsed.title : "",
      body: typeof parsed.body === "string" ? parsed.body : "",
      clientRef: typeof parsed.clientRef === "string" ? parsed.clientRef : null,
      impact: parsed.impact === "blocking" ? "blocking" : "not_blocking",
      relatedRef: typeof parsed.relatedRef === "string" ? parsed.relatedRef : null,
    };
  } catch {
    return EMPTY;
  }
}

function emit(): void {
  for (const listener of listeners) listener();
}

/** Bind the store to the signed-in person (the provider calls it once). */
export function bindDraftOwner(userId: string): void {
  if (owner === userId) return;
  owner = userId;
  state = restore();
  emit();
}

export function getDraft(): Draft {
  return state;
}

export function updateDraft(patch: Partial<Draft> | ((d: Draft) => Partial<Draft>)): void {
  const next = typeof patch === "function" ? patch(state) : patch;
  state = { ...state, ...next };
  persist(state);
  emit();
}

export function updateImage(localId: string, patch: Partial<DraftImage>): void {
  updateDraft((d) => ({ images: d.images.map((img) => (img.localId === localId ? { ...img, ...patch } : img)) }));
}

export function clearDraft(): void {
  for (const img of state.images) {
    try {
      URL.revokeObjectURL(img.previewUrl);
    } catch {
      // Already gone.
    }
  }
  state = EMPTY;
  persist(state);
  emit();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useDraft(): Draft {
  return useSyncExternalStore(subscribe, getDraft, () => EMPTY);
}

/** Tests only: forget the in-memory draft (and the stored text unless kept). */
export function resetSupportDraftForTests(opts: { keepStorage?: boolean } = {}): void {
  if (!opts.keepStorage) {
    try {
      const k = key();
      if (k) localStorage.removeItem(k);
    } catch {
      // ignore
    }
  }
  owner = null;
  state = EMPTY;
  emit();
}
