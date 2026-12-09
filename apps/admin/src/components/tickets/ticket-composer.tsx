"use client";

import { Eye, Lock, Paperclip, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import { Button, Tabs, TabsContent, TabsList, TabsTrigger, Textarea } from "@nexus/ui";
import { ImageTooLarge, normalizeImage } from "@nexus/ui/lib/normalize-image";

import { addTicketNoteAction, replyTicketAction } from "@/app/(dashboard)/tickets/actions";
import { BODY_MAX, IMAGE_TYPES, MAX_IMAGES } from "@/lib/tickets";
import { settleAction } from "@/lib/settle-action";

type Mode = "reply" | "note";

type Pending = { key: number; name: string; preview: string; id: string | null };

const UPLOAD_ERROR: Record<number, string> = {
  401: "tu sesión caducó; vuelve a entrar",
  403: "tu rol no puede subir imágenes",
  413: "pesa demasiado incluso reducida",
  415: "no es una imagen PNG, JPEG o WebP",
  429: "hay demasiadas imágenes sin enviar; envía o quita alguna antes",
};

class UploadRefused extends Error {
  constructor(readonly status: number) {
    super(`upload refused: ${status}`);
  }
}

/**
 * Spec 087 (T037; requisitos 8.2, 8.3, 2.1, 2.5) — «Responder al partner» and
 * «Nota interna», two modes with a draft each. A reply takes images pasted with
 * ⌘V (or chosen), uploaded one by one through the panel's route; a note is text
 * only. Without a partner who sees the ticket there is no reply mode.
 */
export function TicketComposer({ ticketRef, canReply }: { ticketRef: string; canReply: boolean }) {
  const router = useRouter();
  const id = useId();
  const [mode, setMode] = useState<Mode>(canReply ? "reply" : "note");
  const [drafts, setDrafts] = useState<Record<Mode, string>>({ reply: "", note: "" });
  const [images, setImages] = useState<Pending[]>([]);
  const [problems, setProblems] = useState<string[]>([]);
  const [failure, setFailure] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const nextKey = useRef(0);
  const fileInput = useRef<HTMLInputElement>(null);
  const boxes = useRef<Record<Mode, HTMLTextAreaElement | null>>({ reply: null, note: null });

  const active: Mode = canReply ? mode : "note";
  const uploading = images.some((i) => i.id === null);

  // Free the previews when the composer goes away.
  const previews = useRef(images);
  useEffect(() => {
    previews.current = images;
  }, [images]);
  useEffect(() => () => previews.current.forEach((i) => URL.revokeObjectURL(i.preview)), []);

  async function upload(file: File, key: number) {
    let message: string | null = null;
    try {
      // Same canvas pass as the console (research R2): at most 2560 px and
      // 4 MB, so it fits Vercel's 4.5 MB per request.
      let normalized: Awaited<ReturnType<typeof normalizeImage>>;
      try {
        normalized = await normalizeImage(file);
      } catch (err) {
        throw err instanceof ImageTooLarge ? new UploadRefused(413) : err;
      }
      const ext = normalized.type === "image/jpeg" ? "jpg" : normalized.type.split("/")[1] ?? "png";
      const base = file.name.replace(/\.[^.]+$/, "") || "imagen";
      const form = new FormData();
      form.set("file", new File([normalized.blob], `${base}.${ext}`, { type: normalized.type }));
      const res = await fetch("/api/tickets/uploads", { method: "POST", body: form });
      if (res.ok) {
        const data = (await res.json()) as { id?: unknown };
        if (typeof data.id === "string") {
          setImages((all) => all.map((i) => (i.key === key ? { ...i, id: data.id as string } : i)));
          return;
        }
        message = "no se pudo subir";
      } else {
        message = UPLOAD_ERROR[res.status] ?? "no se pudo subir";
      }
    } catch (err) {
      message = err instanceof UploadRefused ? (UPLOAD_ERROR[err.status] ?? "no se pudo subir") : "no se pudo subir; revisa la conexión";
    }
    setImages((all) => {
      const gone = all.find((i) => i.key === key);
      if (gone) URL.revokeObjectURL(gone.preview);
      return all.filter((i) => i.key !== key);
    });
    setProblems((p) => [...p, `${file.name}: ${message}`]);
  }

  function addFiles(files: File[]) {
    const found: string[] = [];
    const room = MAX_IMAGES - images.length;
    const accepted: File[] = [];
    for (const file of files) {
      if (!(IMAGE_TYPES as readonly string[]).includes(file.type)) found.push(`${file.name}: solo PNG, JPEG o WebP`);
      else if (accepted.length >= room) found.push(`${file.name}: como mucho ${MAX_IMAGES} imágenes por respuesta`);
      else accepted.push(file);
    }
    setProblems(found);
    setFailure(null);
    for (const file of accepted) {
      const key = nextKey.current++;
      setImages((all) => [...all, { key, name: file.name, preview: URL.createObjectURL(file), id: null }]);
      void upload(file, key);
    }
  }

  function removeImage(key: number) {
    setImages((all) => {
      const gone = all.find((i) => i.key === key);
      if (gone) URL.revokeObjectURL(gone.preview);
      return all.filter((i) => i.key !== key);
    });
  }

  function onPaste(event: React.ClipboardEvent<HTMLTextAreaElement>, target: Mode) {
    const files = Array.from(event.clipboardData?.files ?? []);
    if (files.length === 0) return;
    const text = event.clipboardData.getData?.("text/plain") ?? "";
    if (!text) event.preventDefault();
    if (target === "note") {
      setNotice("Las notas internas son solo texto: para enviar una imagen, responde al partner.");
      return;
    }
    addFiles(files);
  }

  async function send() {
    const text = drafts[active].trim();
    setFailure(null);
    if (!text) {
      setFailure(active === "reply" ? "Escribe la respuesta." : "Escribe la nota.");
      boxes.current[active]?.focus();
      return;
    }
    if (active === "reply" && uploading) {
      setFailure("Espera a que terminen de subir las imágenes.");
      return;
    }
    setBusy(true);
    try {
      const result =
        active === "reply"
          ? await settleAction(replyTicketAction(
              ticketRef,
              text,
              images.flatMap((i) => (i.id ? [i.id] : [])),
            ))
          : await settleAction(addTicketNoteAction(ticketRef, text));
      if (!result.ok) {
        setFailure(result.error);
        return;
      }
      setDrafts((d) => ({ ...d, [active]: "" }));
      if (active === "reply") {
        images.forEach((i) => URL.revokeObjectURL(i.preview));
        setImages([]);
        setProblems([]);
      }
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  function box(target: Mode) {
    const label = target === "reply" ? "Respuesta al partner" : "Nota interna";
    return (
      <>
        <label htmlFor={`${id}-${target}`} className="sr-only">
          {label}
        </label>
        <Textarea
          id={`${id}-${target}`}
          ref={(el) => {
            boxes.current[target] = el;
          }}
          value={drafts[target]}
          maxLength={BODY_MAX}
          rows={4}
          placeholder={target === "reply" ? "Escribe al partner… Pega capturas con ⌘V." : "Solo para el equipo…"}
          onChange={(e) => setDrafts((d) => ({ ...d, [target]: e.target.value }))}
          onPaste={(e) => onPaste(e, target)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
              e.preventDefault();
              void send();
            }
          }}
          aria-describedby={`${id}-${target}-hint`}
          className="min-h-24 rounded-b-none border-0 bg-transparent text-pretty focus-visible:ring-inset dark:bg-transparent"
        />
      </>
    );
  }

  const messages =
    failure || problems.length > 0 ? (
      <div role="alert" className="flex flex-col gap-1 text-sm text-pretty text-destructive">
        {failure ? <p>{failure}</p> : null}
        {problems.map((p) => (
          <p key={p}>{p}</p>
        ))}
      </div>
    ) : null;

  const replyPanel = (
    <div className="flex min-w-0 flex-col rounded-md border border-border bg-card">
      {box("reply")}
      {images.length > 0 ? (
        <ul aria-label="Imágenes adjuntas" className="flex flex-wrap gap-2 px-3 pb-3">
          {images.map((image) => (
            <li key={image.key} className="relative">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={image.preview}
                alt={image.name}
                width={64}
                height={64}
                className="size-16 rounded-md border border-border object-cover"
              />
              {image.id === null ? <span className="sr-only">Subiendo…</span> : null}
              <Button
                type="button"
                variant="outline"
                size="icon-xs"
                aria-label={`Quitar ${image.name}`}
                className="absolute -top-2 -right-2 rounded-full bg-background"
                onClick={() => removeImage(image.key)}
              >
                <X aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
      <div className="flex min-w-0 flex-wrap items-center gap-2 border-t border-border px-3 py-2">
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label="Adjuntar imagen"
          disabled={images.length >= MAX_IMAGES}
          onClick={() => fileInput.current?.click()}
        >
          <Paperclip aria-hidden="true" />
        </Button>
        <input
          ref={fileInput}
          type="file"
          accept={IMAGE_TYPES.join(",")}
          multiple
          tabIndex={-1}
          aria-hidden="true"
          className="sr-only"
          onChange={(e) => {
            addFiles(Array.from(e.target.files ?? []));
            e.target.value = "";
          }}
        />
        <span id={`${id}-reply-hint`} data-composer-hint className="inline-flex min-w-0 items-center gap-1 text-xs text-muted-foreground">
          <Eye aria-hidden="true" className="size-4 shrink-0" />
          Lo ve el partner
        </span>
        <span className="flex-1" />
        <Button type="button" onClick={() => void send()} loading={busy} disabled={uploading}>
          Enviar al partner
        </Button>
      </div>
    </div>
  );

  const notePanel = (
    <div data-internal className="flex min-w-0 flex-col rounded-md border border-status-warning-border bg-status-warning-bg">
      {box("note")}
      <div className="flex min-w-0 flex-wrap items-center gap-2 border-t border-status-warning-border px-3 py-2">
        <span id={`${id}-note-hint`} data-composer-hint className="inline-flex min-w-0 items-center gap-1 text-xs font-medium">
          <Lock aria-hidden="true" className="size-4 shrink-0" />
          Nota interna · solo equipo
        </span>
        <span className="flex-1" />
        <Button type="button" variant="outline" onClick={() => void send()} loading={busy}>
          Guardar nota
        </Button>
      </div>
      {notice ? (
        <p role="status" className="px-3 pb-2 text-xs text-pretty">
          {notice}
        </p>
      ) : null}
    </div>
  );

  if (!canReply) {
    return (
      <section aria-labelledby={`${id}-heading`} className="flex min-w-0 flex-col gap-2">
        <h2 id={`${id}-heading`} className="text-sm font-semibold">
          Nota interna
        </h2>
        <p className="text-xs text-pretty text-muted-foreground">El partner no ve este ticket: solo se pueden dejar notas para el equipo.</p>
        {notePanel}
        {messages}
      </section>
    );
  }

  return (
    <section aria-label="Responder" className="flex min-w-0 flex-col gap-2">
      {/* `flex-col` by hand, as the console does: the primitive's
          `data-horizontal:` variant never matches Base UI's `data-orientation`. */}
      <Tabs
        value={mode}
        className="min-w-0 flex-col gap-2"
        onValueChange={(value) => {
          setMode(value as Mode);
          setFailure(null);
          setNotice(null);
        }}
      >
        <TabsList aria-label="Modo de respuesta">
          <TabsTrigger value="reply">
            <Eye aria-hidden="true" />
            Responder al partner
          </TabsTrigger>
          <TabsTrigger value="note">
            <Lock aria-hidden="true" />
            Nota interna
          </TabsTrigger>
        </TabsList>
        <TabsContent value="reply">{replyPanel}</TabsContent>
        <TabsContent value="note">{notePanel}</TabsContent>
      </Tabs>
      {messages}
    </section>
  );
}
