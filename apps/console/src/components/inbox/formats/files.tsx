"use client";

import { FileIcon, FileText, ImageIcon, Mic, Smile, Video } from "lucide-react";
import * as React from "react";

import { Skeleton, cn, formatBytes } from "@nexus/ui";

import { useLocale, useT } from "@/i18n/client";
import type { InboxMedia, InboxThreadItem } from "@/lib/backend/inbox";
import { inboxMediaUrl } from "@/lib/inbox-urls";

import { FileLink, FileNotice, quiet, surface, usePrefersReducedMotion, useFileLoad, type Tone } from "./frame";
import { docType, playable } from "./read";

/**
 * Spec 103 (1.1, 6.1, 6.3): the files of a message, each with its five states.
 * The bytes always come through the BFF route (`/api/lite/inbox/media/{id}`),
 * never from a storage link or the provider's CDN, and every box keeps its
 * final size while it loads (no CLS).
 */

type FileKind = "image" | "sticker" | "audio" | "video" | "document";

/** A file kind the API names (`media.kind`), as one of the five the Inbox paints. */
export function fileKind(kind: string | null | undefined): FileKind {
  return kind === "image" || kind === "sticker" || kind === "audio" || kind === "video" ? kind : "document";
}

export function FileBody({ item, tone }: { item: InboxThreadItem; tone: Tone }) {
  const media = item.media;
  if (!media?.kind) return null;
  // A story whose copy was not kept (D8): without the file nobody knows whether it
  // was a photo or a video. The API sends `kind="document"` for the 1.3.1 app; the
  // Inbox decides by the format, not by that kind, and names no type it does not know.
  if (item.format === "story" && media.stored === false) return <Missing kind={null} tone={tone} />;
  const props = { id: item.id, media, tone };
  switch (fileKind(media.kind)) {
    case "image":
      return <ImageFile {...props} />;
    case "sticker":
      return <StickerFile {...props} />;
    case "audio":
      return <AudioFile {...props} />;
    case "video":
      return <VideoFile {...props} />;
    default:
      return <DocumentFile {...props} />;
  }
}

type FileProps = { id: string; media: InboxMedia; tone: Tone };

/** The name of each kind, for the screen reader and the notices (7.1). */
function useKindName() {
  const t = useT();
  return (kind: FileKind) => {
    switch (kind) {
      case "image":
        return t("inbox.media.image");
      case "sticker":
        return t("inbox.format.sticker");
      case "audio":
        return t("inbox.media.audio");
      case "video":
        return t("inbox.media.video");
      default:
        return t("inbox.media.document");
    }
  };
}

const ICON = { image: ImageIcon, sticker: Smile, audio: Mic, video: Video, document: FileText } as const;

/**
 * Empty: no copy was kept (the download failed or it was too big). Nothing is asked for.
 * `kind: null` is a file whose type is not known (a story's picture or video): «Archivo».
 */
function Missing({ kind, tone }: { kind: FileKind | null; tone: Tone }) {
  const t = useT();
  const kindName = useKindName();
  const name = kind ? kindName(kind) : t("inbox.row.media");
  return <FileNotice label={name} icon={kind ? ICON[kind] : FileIcon} tone={tone} format={kind ?? "file"} message={t("inbox.file.missing")} />;
}

/** Error: it did not load. «Reintentar», and the file itself to open or save. */
function Failed({ kind, tone, src, name, onRetry, open = false }: { kind: FileKind; tone: Tone; src: string; name: string; onRetry: () => void; open?: boolean }) {
  const t = useT();
  return (
    <FileNotice label={useKindName()(kind)} icon={ICON[kind]} tone={tone} format={kind} message={t("inbox.file.error")} onRetry={onRetry}>
      <FileLink href={src} download={!open} tone={tone}>
        {open ? t("inbox.media.open", { name }) : t("inbox.file.download", { name })}
      </FileLink>
    </FileNotice>
  );
}

// ── image ───────────────────────────────────────────────────────────────

function ImageFile({ id, media, tone }: FileProps) {
  const t = useT();
  const file = useFileLoad();
  const src = inboxMediaUrl(id);
  const name = media.filename ?? t("inbox.media.image");
  const check = useAlreadyLoaded(file.loaded);
  if (media.stored === false) return <Missing kind="image" tone={tone} />;
  // Spec 030: an image that does not load falls back to its file link, never the browser's broken icon.
  if (file.phase === "error") return <Failed kind="image" tone={tone} src={src} name={name} onRetry={file.retry} open />;
  return (
    <a
      href={src}
      target="_blank"
      rel="noopener noreferrer"
      data-format="image"
      className="relative block max-w-full overflow-hidden rounded-md bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
    >
      {/* eslint-disable-next-line @next/next/no-img-element -- the bytes come from our own BFF route, not a static asset */}
      <img
        key={file.attempt}
        ref={check}
        src={src}
        alt={name}
        width={220}
        height={148}
        loading="lazy"
        onLoad={file.loaded}
        onError={file.failed}
        className="block h-auto w-56 max-w-full object-cover"
      />
      {file.phase === "loading" ? <Skeleton className="pointer-events-none absolute inset-0 rounded-none" /> : null}
    </a>
  );
}

/** An image that finished before React listened (from the cache) still counts as loaded. */
function useAlreadyLoaded(loaded: () => void) {
  return React.useCallback(
    (img: HTMLImageElement | null) => {
      if (img?.complete && img.naturalWidth > 0) loaded();
    },
    [loaded],
  );
}

// ── sticker ─────────────────────────────────────────────────────────────

/**
 * Seen, with a name, and without a bubble. With `prefers-reduced-motion` an
 * animated one stands still (7.3): the API does not say whether it moves, so
 * every sticker is drawn once onto a canvas — the HTML spec has `drawImage`
 * take the first frame of an animation.
 */
function StickerFile({ id, media, tone }: FileProps) {
  const t = useT();
  const file = useFileLoad();
  const still = usePrefersReducedMotion();
  const src = inboxMediaUrl(id);
  const name = t("inbox.format.sticker");
  const check = useAlreadyLoaded(file.loaded);
  if (media.stored === false) return <Missing kind="sticker" tone={tone} />;
  if (file.phase === "error") return <Failed kind="sticker" tone={tone} src={src} name={media.filename ?? name} onRetry={file.retry} open />;
  return (
    <span data-format="sticker" className="relative block aspect-square w-32 max-w-full">
      {still ? (
        <StillImage key={file.attempt} src={src} label={name} onLoad={file.loaded} onError={file.failed} className="size-full" />
      ) : (
        // eslint-disable-next-line @next/next/no-img-element -- the bytes come from our own BFF route, not a static asset
        <img
          key={file.attempt}
          ref={check}
          src={src}
          alt={name}
          width={128}
          height={128}
          loading="lazy"
          onLoad={file.loaded}
          onError={file.failed}
          className="block size-full object-contain"
        />
      )}
      {file.phase === "loading" ? <Skeleton className="pointer-events-none absolute inset-0" /> : null}
    </span>
  );
}

/** One frame of an image, on a canvas: what a sticker is when motion is reduced. */
function StillImage({ src, label, onLoad, onError, className }: { src: string; label: string; onLoad: () => void; onError: () => void; className?: string }) {
  const ref = React.useRef<HTMLCanvasElement>(null);
  // `onLoad` and `onError` come from `useFileLoad`, stable across renders.
  React.useEffect(() => {
    const img = new window.Image();
    img.onload = () => {
      const canvas = ref.current;
      const ctx = canvas?.getContext("2d");
      if (!canvas || !ctx) return onError();
      const w = img.naturalWidth || canvas.width;
      const h = img.naturalHeight || canvas.height;
      const scale = Math.min(canvas.width / w, canvas.height / h);
      ctx.drawImage(img, (canvas.width - w * scale) / 2, (canvas.height - h * scale) / 2, w * scale, h * scale);
      onLoad();
    };
    img.onerror = () => onError();
    img.src = src;
    return () => {
      img.onload = null;
      img.onerror = null;
    };
  }, [src, onLoad, onError]);
  // 256 × 256 drawn into 128 CSS px: sharp on a 2× screen.
  return <canvas ref={ref} role="img" aria-label={label} width={256} height={256} className={cn("block", className)} />;
}

// ── audio and video ─────────────────────────────────────────────────────

/**
 * `preload="metadata"` gives the duration before anyone presses play (1.1);
 * the route answers ranges (D5). iOS does not preload at all: it says so with
 * `suspend`, which also ends the skeleton — the controls are never covered.
 */
function AudioFile({ id, media, tone }: FileProps) {
  const t = useT();
  const file = useFileLoad();
  const src = inboxMediaUrl(id);
  const name = media.filename ?? t("inbox.media.audio");
  if (media.stored === false) return <Missing kind="audio" tone={tone} />;
  if (!playable("audio", media.mime)) return <Unplayable kind="audio" tone={tone} src={src} name={name} />;
  if (file.phase === "error") return <Failed kind="audio" tone={tone} src={src} name={name} onRetry={file.retry} />;
  return (
    <div data-format="audio" className="flex max-w-full flex-col gap-1">
      <span className={cn("flex max-w-full items-center gap-2 rounded-md px-3 py-2 text-sm", surface[tone === "agent" ? "muted" : tone])}>
        <Mic className="size-4 shrink-0" aria-hidden="true" />
        <span className="relative block w-56 max-w-full min-w-0">
          <audio
            key={file.attempt}
            controls
            preload="metadata"
            src={src}
            aria-label={name}
            onLoadedMetadata={file.loaded}
            onSuspend={file.loaded}
            onError={file.failed}
            className="block h-8 w-56 max-w-full min-w-0"
          >
            {t("inbox.media.audio")}
          </audio>
          {file.phase === "loading" ? <Skeleton className="pointer-events-none absolute inset-0" /> : null}
        </span>
      </span>
      {media.transcript ? (
        <span className={cn("max-w-xs text-xs italic text-pretty", quiet.muted)}>{t("inbox.media.transcript", { text: media.transcript })}</span>
      ) : null}
    </div>
  );
}

/**
 * Plays inside the Inbox, in a square box (phones record upright and sideways)
 * that keeps its size while it loads.
 */
function VideoFile({ id, media, tone }: FileProps) {
  const t = useT();
  const file = useFileLoad();
  const src = inboxMediaUrl(id);
  const name = media.filename ?? t("inbox.media.video");
  if (media.stored === false) return <Missing kind="video" tone={tone} />;
  if (!playable("video", media.mime)) return <Unplayable kind="video" tone={tone} src={src} name={name} />;
  if (file.phase === "error") return <Failed kind="video" tone={tone} src={src} name={name} onRetry={file.retry} />;
  return (
    <div data-format="video" className="relative w-56 max-w-full overflow-hidden rounded-md bg-muted">
      <video
        key={file.attempt}
        controls
        preload="metadata"
        playsInline
        src={src}
        aria-label={name}
        width={224}
        height={224}
        onLoadedMetadata={file.loaded}
        onSuspend={file.loaded}
        onError={file.failed}
        className="block aspect-square h-auto w-full bg-muted object-contain"
      />
      {file.phase === "loading" ? <Skeleton className="pointer-events-none absolute inset-0 rounded-none" /> : null}
    </div>
  );
}

/** Partial: the file is there but this browser does not play that format (a 3GPP video, an AMR audio). */
function Unplayable({ kind, tone, src, name }: { kind: FileKind; tone: Tone; src: string; name: string }) {
  const t = useT();
  return (
    <FileNotice label={useKindName()(kind)} icon={ICON[kind]} tone={tone} format={kind} message={t("inbox.file.unplayable")}>
      <FileLink href={src} download tone={tone}>
        {t("inbox.file.download", { name })}
      </FileLink>
    </FileNotice>
  );
}

// ── document ────────────────────────────────────────────────────────────

/** Its name, its type and its size, and it opens (inline types) or downloads (the rest), as the route decides. */
function DocumentFile({ id, media, tone }: FileProps) {
  const t = useT();
  const locale = useLocale();
  const metaId = React.useId();
  if (media.stored === false) return <Missing kind="document" tone={tone} />;
  const src = inboxMediaUrl(id);
  const name = media.filename ?? t("inbox.media.document");
  const meta = [docType(media.mime, media.filename), media.size_bytes ? formatBytes(media.size_bytes, locale) : null].filter(Boolean).join(" · ");
  return (
    <div role="group" aria-label={t("inbox.media.document")} data-format="document" className="w-64 max-w-full min-w-0">
      <a
        href={src}
        target="_blank"
        rel="noopener noreferrer"
        aria-label={t("inbox.media.open", { name })}
        aria-describedby={meta ? metaId : undefined}
        className={cn(
          "flex min-h-6 max-w-full items-center gap-2 rounded-md px-3 py-2 text-sm underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring",
          surface[tone === "agent" ? "muted" : tone],
        )}
      >
        <FileText className="size-4 shrink-0" aria-hidden="true" />
        <span className="flex min-w-0 flex-col">
          <span title={name} className="truncate font-medium">{name}</span>
          {meta ? (
            <span id={metaId} className={cn("text-xs", quiet[tone === "agent" ? "muted" : tone])}>
              {meta}
            </span>
          ) : null}
        </span>
      </a>
    </div>
  );
}
