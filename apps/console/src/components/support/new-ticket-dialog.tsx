"use client";

import { Bug, Camera, CircleHelp, Lightbulb, Pencil, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import * as React from "react";

import {
  Button,
  buttonVariants,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Field,
  Input,
  NativeSelect,
  Textarea,
} from "@nexus/ui";

import { useLocale, useT } from "@/i18n/client";

import { AnnotationEditor } from "./annotation-editor";
import { canCapture, captureView } from "./capture";
import { ChoiceGroup } from "./choice-group";
import { updateDraft, useDraft, type DraftImage, type DraftKind } from "./draft-store";
import { useSupport } from "./support-context";
import { buildTicketContext } from "./ticket-context";

/**
 * Spec 087, historia 1 (requisitos 1 y 2): «Nuevo ticket», 560 px, opaco, sobre
 * cualquier vista. Los errores salen al pulsar «Enviar ticket», nunca mientras
 * se escribe. Si el envío falla no se cierra ni pierde nada. Lo escrito y las
 * capturas se quedan en el borrador al cerrar (`draft-store`).
 */
export function NewTicketDialog() {
  const support = useSupport();
  const draft = useDraft();
  const popupRef = React.useRef<HTMLDivElement>(null);
  if (!support) return null;
  const { open, setOpen, sent } = support;

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent
        ref={popupRef}
        className="max-h-[calc(100svh-2rem)] overflow-y-auto sm:max-w-140"
        initialFocus={() => popupRef.current?.querySelector<HTMLElement>('input[type="radio"]:checked, [data-autofocus]') ?? true}
      >
        {sent ? <SentView ticketRef={sent} onClose={() => setOpen(false)} /> : <TicketForm key={draft.relatedRef ?? "new"} />}
      </DialogContent>
    </Dialog>
  );
}

function SentView({ ticketRef, onClose }: { ticketRef: string; onClose: () => void }) {
  const t = useT();
  return (
    <>
      <DialogHeader>
        <DialogTitle>{t("support.sent.title", { ref: ticketRef })}</DialogTitle>
        <DialogDescription>{t("support.sent.body")}</DialogDescription>
      </DialogHeader>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>
          {t("support.sent.close")}
        </Button>
        {/* A link that looks like a button: it navigates, so it is announced as a link. */}
        <Link href={`/soporte/${ticketRef}`} onClick={onClose} className={buttonVariants()} data-autofocus>
          {t("support.sent.view")}
        </Link>
      </DialogFooter>
    </>
  );
}

const KIND_ICONS: Record<DraftKind, React.ReactNode> = {
  bug: <Bug />,
  idea: <Lightbulb />,
  question: <CircleHelp />,
};

function TicketForm() {
  const support = useSupport()!;
  const t = useT();
  const locale = useLocale();
  const pathname = usePathname();
  const draft = useDraft();
  const [errors, setErrors] = React.useState<{ title: boolean; body: boolean }>({ title: false, body: false });
  const [showContext, setShowContext] = React.useState(false);
  const titleRef = React.useRef<HTMLInputElement>(null);
  const bodyRef = React.useRef<HTMLTextAreaElement>(null);
  const fileRef = React.useRef<HTMLInputElement>(null);
  const uploading = draft.images.some((i) => i.status === "uploading");
  const [capturing, setCapturing] = React.useState(false);
  const [captureFailed, setCaptureFailed] = React.useState(false);
  const [editing, setEditing] = React.useState<string | null>(null);
  // The form only mounts in the browser, when the dialog opens.
  const [captureAvailable] = React.useState(canCapture);
  const editingImage = draft.images.find((i) => i.localId === editing) ?? null;

  async function capture() {
    setCapturing(true);
    setCaptureFailed(false);
    try {
      const blob = await captureView();
      const [id] = support.addImages([blob], "capture", ["captura.png"]);
      if (id) setEditing(id);
    } catch {
      // No plan B (D8): say it, and the partner pastes their own (3.4).
      setCaptureFailed(true);
    } finally {
      setCapturing(false);
    }
  }

  function onSubmit(event?: React.FormEvent) {
    event?.preventDefault();
    const missing = { title: !draft.title.trim(), body: !draft.body.trim() };
    setErrors(missing);
    if (missing.title) return titleRef.current?.focus();
    if (missing.body) return bodyRef.current?.focus();
    void support.submit();
  }

  function onPaste(event: React.ClipboardEvent) {
    const files = Array.from(event.clipboardData?.files ?? []).filter((f) => f.type.startsWith("image/"));
    if (!files.length) return;
    event.preventDefault();
    support.addImages(files, "paste");
  }

  function onDrop(event: React.DragEvent) {
    event.preventDefault();
    const files = Array.from(event.dataTransfer?.files ?? []);
    if (files.length) support.addImages(files, "file");
  }

  const kind = draft.kind;
  const sendError = support.sendError;

  return (
    <form noValidate onSubmit={onSubmit} onPaste={onPaste} className="flex min-w-0 flex-col gap-5">
      <DialogHeader>
        <DialogTitle>{t("support.new.title")}</DialogTitle>
        <DialogDescription>{t("support.new.description")}</DialogDescription>
        {draft.relatedRef ? (
          <p className="text-xs text-muted-foreground">{t("support.new.related", { ref: draft.relatedRef })}</p>
        ) : null}
      </DialogHeader>

      <ChoiceGroup
        label={t("support.new.kind.label")}
        name="support-kind"
        value={kind}
        onChange={(value) => updateDraft({ kind: value })}
        choices={(["bug", "idea", "question"] as const).map((value) => ({
          value,
          label: t(`support.new.kind.${value}`),
          icon: KIND_ICONS[value],
        }))}
      />

      <Field label={t("support.new.title.label")} error={errors.title ? t("support.new.error.title") : undefined} required>
        {(a11y) => (
          <Input
            {...a11y}
            ref={titleRef}
            value={draft.title}
            maxLength={120}
            placeholder={t(`support.new.title.placeholder.${kind}`)}
            onChange={(e) => {
              updateDraft({ title: e.target.value });
              if (errors.title) setErrors((x) => ({ ...x, title: false }));
            }}
          />
        )}
      </Field>

      <Field
        label={t(`support.new.body.label.${kind}`)}
        hint={t(`support.new.body.hint.${kind}`)}
        error={errors.body ? t("support.new.error.body") : undefined}
        required
      >
        {(a11y) => (
          <Textarea
            {...a11y}
            ref={bodyRef}
            rows={5}
            value={draft.body}
            maxLength={5000}
            className="text-pretty"
            onChange={(e) => {
              updateDraft({ body: e.target.value });
              if (errors.body) setErrors((x) => ({ ...x, body: false }));
            }}
          />
        )}
      </Field>

      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        {support.clients && support.clients.length > 0 ? (
          <Field label={t("support.new.client.label")} optionalLabel={t("support.new.optional")}>
            {(a11y) => (
              <NativeSelect
                {...a11y}
                value={draft.clientRef ?? ""}
                onChange={(e) => updateDraft({ clientRef: e.target.value || null })}
              >
                <option value="">{t("support.new.client.none")}</option>
                {support.clients!.map((c) => (
                  <option key={c.ref} value={c.ref}>
                    {c.name}
                  </option>
                ))}
              </NativeSelect>
            )}
          </Field>
        ) : null}
        {kind === "bug" ? (
          <ChoiceGroup
            label={t("support.new.impact.label")}
            name="support-impact"
            value={draft.impact}
            onChange={(value) => updateDraft({ impact: value })}
            choices={(["blocking", "not_blocking"] as const).map((value) => ({ value, label: t(`support.new.impact.${value}`) }))}
          />
        ) : null}
      </div>

      <section aria-labelledby="support-images-label" className="flex min-w-0 flex-col gap-2">
        <div className="flex items-baseline gap-2">
          <span id="support-images-label" className="text-sm font-medium">
            {t("support.new.images.label")}
          </span>
          <span className="text-xs text-muted-foreground">{t("support.new.optional")}</span>
        </div>
        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={onDrop}
          className="flex min-w-0 flex-col items-start gap-2 rounded-md border border-dashed border-border px-4 py-3 text-sm text-muted-foreground"
        >
          <p className="text-pretty">
            {t("support.new.images.drop")}{" "}
            <button
              type="button"
              className="font-medium text-foreground underline underline-offset-3 outline-none hover:text-primary focus-visible:ring-2 focus-visible:ring-ring"
              onClick={() => fileRef.current?.click()}
            >
              {t("support.new.images.choose")}
            </button>
          </p>
          <p className="text-xs">{t("support.new.images.hint")}</p>
          <input
            ref={fileRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            multiple
            className="sr-only"
            tabIndex={-1}
            aria-hidden="true"
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              if (files.length) support.addImages(files, "file");
              e.target.value = "";
            }}
          />
        </div>
        {captureAvailable ? (
          <Button type="button" variant="outline" size="sm" className="self-start" disabled={capturing} onClick={() => void capture()}>
            <Camera aria-hidden="true" /> {t(capturing ? "support.new.images.capturing" : "support.new.images.capture")}
          </Button>
        ) : null}
        {captureFailed ? (
          <p role="alert" className="text-xs text-destructive text-pretty">
            {t("support.new.images.capture.failed")}
          </p>
        ) : null}
        <ImageList images={draft.images} onRemove={support.removeImage} onEdit={setEditing} />
        <AnnotationEditor
          open={editingImage !== null}
          src={editingImage?.previewUrl || null}
          source={editingImage?.source ?? "paste"}
          onCancel={() => setEditing(null)}
          onUse={(flattened) => {
            if (editingImage) void support.replaceImage(editingImage.localId, flattened);
            setEditing(null);
          }}
        />
        {support.imageNotice === "too_many" ? (
          <p role="alert" className="text-xs text-destructive">
            {t("support.new.images.error.too_many")}
          </p>
        ) : null}
      </section>

      <div className="flex min-w-0 flex-col gap-2 rounded-md bg-muted px-4 py-3 text-xs text-muted-foreground">
        <p className="text-pretty">{t("support.new.context.summary")}</p>
        <button
          type="button"
          aria-expanded={showContext}
          className="self-start font-medium text-foreground underline underline-offset-3 outline-none focus-visible:ring-2 focus-visible:ring-ring"
          onClick={() => setShowContext((v) => !v)}
        >
          {t(showContext ? "support.new.context.hide" : "support.new.context.show")}
        </button>
        {showContext ? <ContextList context={buildTicketContext({ path: pathname, shell: support.shell, build: support.build, locale })} /> : null}
      </div>

      {sendError ? (
        <div role="alert" className="flex min-w-0 flex-wrap items-center gap-3 rounded-md border border-destructive/40 px-4 py-3 text-sm text-destructive">
          <span className="min-w-0 flex-1 text-pretty">
            {t(sendError === "rate" ? "support.new.error.rate" : sendError === "upload" ? "support.new.error.upload" : "support.new.error.failed")}
          </span>
          <Button type="button" variant="outline" size="sm" onClick={() => onSubmit()}>
            {t("support.new.retry")}
          </Button>
        </div>
      ) : null}

      <DialogFooter className="items-center">
        <Link
          href="/soporte"
          onClick={() => support.setOpen(false)}
          className="mr-auto text-sm text-muted-foreground underline-offset-3 hover:text-foreground hover:underline max-sm:self-start"
        >
          {t("support.new.mine")}
        </Link>
        <Button type="button" variant="outline" onClick={() => support.setOpen(false)}>
          {t("support.new.cancel")}
        </Button>
        <Button type="submit" disabled={support.sending || uploading}>
          {t(support.sending ? "support.new.sending" : "support.new.send")}
        </Button>
      </DialogFooter>
    </form>
  );
}

function ImageList({ images, onRemove, onEdit }: { images: DraftImage[]; onRemove: (id: string) => void; onEdit: (id: string) => void }) {
  const t = useT();
  if (!images.length) return null;
  return (
    <ul className="flex min-w-0 flex-col gap-2">
      {images.map((img) => (
        <li key={img.localId} className="flex min-w-0 items-center gap-3 rounded-md border border-border px-2 py-2">
          {img.previewUrl ? (
            // eslint-disable-next-line @next/next/no-img-element -- a local object URL, not an asset
            <img src={img.previewUrl} alt="" width={48} height={36} className="h-9 w-12 shrink-0 rounded-sm object-cover" />
          ) : (
            <span aria-hidden="true" className="h-9 w-12 shrink-0 rounded-sm bg-muted" />
          )}
          <span className="flex min-w-0 flex-1 flex-col">
            <span className="truncate text-sm">{img.name}</span>
            {img.status === "uploading" ? (
              <span className="text-xs text-muted-foreground">{t("support.new.images.uploading", { name: img.name })}</span>
            ) : null}
            {img.status === "error" ? (
              <span role="alert" className="text-xs text-destructive">
                {t(`support.new.images.error.${img.error ?? "failed"}`, { name: img.name })}
              </span>
            ) : null}
          </span>
          {img.status !== "error" && img.previewUrl ? (
            <Button type="button" variant="ghost" size="sm" aria-label={t("support.new.images.edit", { name: img.name })} onClick={() => onEdit(img.localId)}>
              <Pencil aria-hidden="true" /> <span className="max-sm:sr-only">{t("support.new.images.edit.short")}</span>
            </Button>
          ) : null}
          <Button type="button" variant="ghost" size="icon-sm" aria-label={t("support.new.images.remove", { name: img.name })} onClick={() => onRemove(img.localId)}>
            <X aria-hidden="true" />
          </Button>
        </li>
      ))}
    </ul>
  );
}

function ContextList({ context }: { context: ReturnType<typeof buildTicketContext> }) {
  const t = useT();
  const rows: [string, string][] = [
    [t("support.new.context.page"), context.path ?? "—"],
    [t("support.new.context.console"), [context.shell, context.build].filter(Boolean).join(" · ") || "—"],
    [t("support.new.context.browser"), context.browser ?? "—"],
    [t("support.new.context.window"), context.viewport ?? "—"],
    [t("support.new.context.language"), [context.language, context.timezone].filter(Boolean).join(" · ") || "—"],
    [
      t("support.new.context.failures"),
      context.failed_request_ids?.length ? context.failed_request_ids.join(", ") : t("support.new.context.none"),
    ],
  ];
  return (
    <dl className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
      {rows.map(([label, value]) => (
        <React.Fragment key={label}>
          <dt>{label}</dt>
          <dd className="min-w-0 break-words text-foreground">{value}</dd>
        </React.Fragment>
      ))}
    </dl>
  );
}
