"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import * as React from "react";
import { toast } from "sonner";

import { discardUploadAction, openTicketAction, supportClientsAction } from "@/app/(console)/soporte/actions";
import { useLocale, useT } from "@/i18n/client";
import { recordFailedRequest } from "@/lib/failed-requests";

import {
  bindDraftOwner,
  clearDraft,
  getDraft,
  updateDraft,
  updateImage,
  type DraftImage,
} from "./draft-store";
import { NewTicketDialog } from "./new-ticket-dialog";
import { ACCEPTED_TYPES, ImageTooLarge, normalizeImage } from "@nexus/ui/lib/normalize-image";
import { settleAction } from "@/lib/settle-action";
import { buildTicketContext } from "./ticket-context";
import { uploadSupportImage } from "./upload-client";

export const MAX_IMAGES = 5;

type SendError = "failed" | "rate" | "upload" | null;

type SupportContextValue = {
  open: boolean;
  setOpen: (open: boolean) => void;
  openNewTicket: (opts?: { relatedRef?: string }) => void;
  /** What happened after «Enviar ticket»: the form, or the ticket it became. */
  sent: string | null;
  sending: boolean;
  sendError: SendError;
  imageNotice: "too_many" | null;
  clients: { ref: string; name: string }[] | null;
  build: string | null;
  shell: "v1" | "v2";
  /** Adds images to the draft and uploads them; returns their local ids. */
  addImages: (files: Blob[], source: DraftImage["source"], names?: string[]) => string[];
  replaceImage: (localId: string, edited: Blob) => Promise<void>;
  /** Tickets with an unread answer from Auphere (4.9): the dot. */
  unread: number;
  refreshUnread: () => void;
  removeImage: (localId: string) => void;
  submit: () => Promise<void>;
  resetSent: () => void;
};

const SupportContext = React.createContext<SupportContextValue | null>(null);

/** `null` outside a partner's console: a client's person has no Soporte (D3). */
export function useSupport(): SupportContextValue | null {
  return React.useContext(SupportContext);
}

let counter = 0;
const localId = () => `img-${Date.now().toString(36)}-${(counter++).toString(36)}`;

function nameFor(blob: Blob, given: string | undefined, index: number): string {
  if (given) return given;
  if (blob instanceof File && blob.name) return blob.name;
  return index === 0 ? "captura.png" : `captura-${index + 1}.png`;
}

/**
 * Spec 087 (historia 1): Soporte inside a partner's console. It holds the
 * «Nuevo ticket» dialog, its draft and its uploads, so a send in flight keeps
 * going if the dialog is closed and still says how it ended (a toast).
 */
export function SupportProvider({
  userId,
  build,
  shell,
  children,
}: {
  userId: string;
  build: string | null;
  shell: "v1" | "v2";
  children: React.ReactNode;
}) {
  const t = useT();
  const locale = useLocale();
  const pathname = usePathname();
  const [open, setOpenState] = React.useState(false);
  const [sent, setSent] = React.useState<string | null>(null);
  const [sending, setSending] = React.useState(false);
  const [sendError, setSendError] = React.useState<SendError>(null);
  const [imageNotice, setImageNotice] = React.useState<"too_many" | null>(null);
  const [clients, setClients] = React.useState<{ ref: string; name: string }[] | null>(null);
  const openRef = React.useRef(open);
  React.useEffect(() => {
    openRef.current = open;
  }, [open]);

  React.useEffect(() => bindDraftOwner(userId), [userId]);

  // 4.9: the dot, at the bell's pace (on mount, on every page, every 60 s,
  // never while the tab is hidden). A background read, not a server action.
  const [unread, setUnread] = React.useState(0);
  const [unreadTick, setUnreadTick] = React.useState(0);
  React.useEffect(() => {
    let alive = true;
    async function tick() {
      if (document.visibilityState === "hidden") return;
      try {
        const res = await fetch("/api/support/unread", { cache: "no-store", headers: { accept: "application/json" } });
        if (!res.ok) return;
        const body = (await res.json()) as { tickets?: number };
        if (alive && typeof body.tickets === "number") setUnread(body.tickets);
      } catch {
        /* keep the last value */
      }
    }
    void tick();
    const h = setInterval(tick, 60_000);
    document.addEventListener("visibilitychange", tick);
    return () => {
      alive = false;
      clearInterval(h);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [pathname, unreadTick]);
  const refreshUnread = React.useCallback(() => setUnreadTick((n) => n + 1), []);

  const setOpen = React.useCallback((next: boolean) => {
    setOpenState(next);
    if (!next) {
      setSent(null);
      setImageNotice(null);
    }
  }, []);

  React.useEffect(() => {
    if (!open || clients !== null) return;
    let alive = true;
    void settleAction(supportClientsAction()).then((res) => {
      if (alive) setClients(res.ok ? res.data : []);
    });
    return () => {
      alive = false;
    };
  }, [open, clients]);

  const openNewTicket = React.useCallback(
    (opts?: { relatedRef?: string }) => {
      if (opts?.relatedRef) updateDraft({ relatedRef: opts.relatedRef });
      setSendError(null);
      setOpen(true);
    },
    [setOpen],
  );

  const uploadOne = React.useCallback(async (id: string, blob: Blob, name: string) => {
    let normalized;
    try {
      normalized = await normalizeImage(blob);
    } catch (err) {
      updateImage(id, { status: "error", error: err instanceof ImageTooLarge ? "too_large" : "failed" });
      return;
    }
    const out = await uploadSupportImage(normalized.blob, name);
    if (out.ok) updateImage(id, { status: "ready", uploadId: out.upload.id, blob: normalized.blob });
    else updateImage(id, { status: "error", error: out.reason });
  }, []);

  const addImages = React.useCallback(
    (files: Blob[], source: DraftImage["source"], names?: string[]) => {
      const room = MAX_IMAGES - getDraft().images.filter((i) => i.status !== "error").length;
      setImageNotice(files.length > room ? "too_many" : null);
      const fresh: { img: DraftImage; blob: Blob }[] = files.slice(0, Math.max(room, 0)).map((blob, i) => {
        const name = nameFor(blob, names?.[i], getDraft().images.length + i);
        const ok = (ACCEPTED_TYPES as readonly string[]).includes(blob.type);
        return {
          blob,
          img: {
            localId: localId(),
            name,
            previewUrl: ok ? URL.createObjectURL(blob) : "",
            source,
            status: ok ? "uploading" : "error",
            ...(ok ? {} : { error: "type" as const }),
          },
        };
      });
      updateDraft((d) => ({ images: [...d.images, ...fresh.map((f) => f.img)] }));
      for (const { img, blob } of fresh) if (img.status === "uploading") void uploadOne(img.localId, blob, img.name);
      return fresh.map((f) => f.img.localId);
    },
    [uploadOne],
  );

  const removeImage = React.useCallback((id: string) => {
    const img = getDraft().images.find((i) => i.localId === id);
    if (!img) return;
    if (img.uploadId) void settleAction(discardUploadAction({ id: img.uploadId }));
    try {
      if (img.previewUrl) URL.revokeObjectURL(img.previewUrl);
    } catch {
      // gone already
    }
    updateDraft((d) => ({ images: d.images.filter((i) => i.localId !== id) }));
    setImageNotice(null);
  }, []);

  /** The editor's «Usar esta captura»: the flattened image replaces the old one. */
  const replaceImage = React.useCallback(
    async (id: string, edited: Blob) => {
      const old = getDraft().images.find((i) => i.localId === id);
      if (!old) return;
      if (old.uploadId) void settleAction(discardUploadAction({ id: old.uploadId }));
      try {
        if (old.previewUrl) URL.revokeObjectURL(old.previewUrl);
      } catch {
        // gone already
      }
      updateImage(id, { status: "uploading", uploadId: undefined, error: undefined, previewUrl: URL.createObjectURL(edited) });
      await uploadOne(id, edited, old.name);
    },
    [uploadOne],
  );

  const submit = React.useCallback(async () => {
    const draft = getDraft();
    setSending(true);
    setSendError(null);
    const res = await settleAction(openTicketAction({
      kind: draft.kind,
      title: draft.title,
      body: draft.body,
      impact: draft.kind === "bug" ? draft.impact : null,
      client_ref: draft.clientRef,
      upload_ids: draft.images.filter((i) => i.status === "ready" && i.uploadId).map((i) => i.uploadId!),
      related_ref: draft.relatedRef,
      context: buildTicketContext({ path: pathname, shell, build, locale }),
    }));
    setSending(false);
    if (!res.ok) {
      if (res.requestId) recordFailedRequest(res.requestId);
      setSendError(res.status === 429 ? "rate" : res.status === 409 ? "upload" : "failed");
      if (!openRef.current) toast.error(t("support.new.error.failed"));
      return;
    }
    const ref = res.data.ticket_ref;
    clearDraft();
    if (openRef.current) {
      setSent(ref);
    } else {
      // Closed before it finished: the ending still gets said (D6: no e-mail).
      toast.success(t("support.sent.title", { ref }), {
        action: <Link href={`/soporte/${ref}`}>{t("support.sent.toast.view")}</Link>,
      });
    }
  }, [build, locale, pathname, shell, t]);

  const value = React.useMemo<SupportContextValue>(
    () => ({
      open,
      setOpen,
      openNewTicket,
      sent,
      sending,
      sendError,
      imageNotice,
      clients,
      build,
      shell,
      addImages,
      replaceImage,
      removeImage,
      submit,
      resetSent: () => setSent(null),
      unread,
      refreshUnread,
    }),
    [open, setOpen, openNewTicket, sent, sending, sendError, imageNotice, clients, build, shell, addImages, replaceImage, removeImage, submit, unread, refreshUnread],
  );

  return (
    <SupportContext.Provider value={value}>
      {children}
      <NewTicketDialog />
    </SupportContext.Provider>
  );
}
