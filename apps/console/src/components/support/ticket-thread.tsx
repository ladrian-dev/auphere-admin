"use client";

import { ArrowLeft, ExternalLink, ImageOff, MoreHorizontal, X } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { toast } from "sonner";

import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  Field,
  Textarea,
  cn,
} from "@nexus/ui";

import { markTicketReadAction, replyTicketAction, transitionTicketAction } from "@/app/(console)/soporte/actions";
import { useLocale, useT } from "@/i18n/client";
import { actionErrorText } from "@/lib/action-error";
import type { TicketAttachment, TicketDetail, TicketTimelineItem, TicketTransition } from "@/lib/backend/support";

import { normalizeImage } from "@nexus/ui/lib/normalize-image";
import { settleAction } from "@/lib/settle-action";
import { MAX_IMAGES, useSupport } from "./support-context";
import { dayText, kindKey, stampText, statusKey } from "./support-words";
import { uploadSupportImage } from "./upload-client";

/**
 * Spec 087, historia 3 (4.3–4.9): one ticket as the partner sees it. Who
 * answers shows a first name and a neutral avatar, never Auphere's logo (D5).
 * Status changes are thin lines between messages. «Marcar como resuelto» and
 * «Copiar enlace» live in the ⋯ menu, never in a modal. No priority,
 * assignee or internal notes: the partner never sees those (the API does not
 * send them either).
 */
export function TicketThread({ initial }: { initial: TicketDetail }) {
  const t = useT();
  const locale = useLocale();
  const support = useSupport();
  const [ticket, setTicket] = React.useState(initial);
  const [busy, setBusy] = React.useState(false);

  React.useEffect(() => {
    void settleAction(markTicketReadAction({ ref: initial.ticket_ref })).then(() => support?.refreshUnread());
    // Once per ticket opened.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initial.ticket_ref]);

  async function move(action: TicketTransition) {
    setBusy(true);
    const res = await settleAction(transitionTicketAction({ ref: ticket.ticket_ref, action }));
    setBusy(false);
    if (res.ok) setTicket(res.data);
    else toast.error(actionErrorText(res, t));
  }

  function appended(item: TicketTimelineItem) {
    setTicket((prev) => ({
      ...prev,
      status: prev.status === "waiting_on_partner" || prev.status === "resolved" ? "in_progress" : prev.status,
      timeline: [...prev.timeline, item],
    }));
  }

  return (
    <div className="flex min-w-0 flex-col gap-6">
      <div className="flex min-w-0 flex-col gap-3">
        <Link href="/soporte" className="inline-flex w-fit items-center gap-1 text-sm text-muted-foreground underline-offset-3 hover:text-foreground hover:underline">
          <ArrowLeft className="size-4" aria-hidden="true" /> {t("support.detail.back")}
        </Link>
        <div className="flex min-w-0 flex-wrap items-start gap-3">
          <h1 className="min-w-0 flex-1 text-xl font-semibold text-balance">{ticket.title}</h1>
          <StatusPill ticket={ticket} />
          <DropdownMenu>
            <DropdownMenuTrigger render={<Button type="button" variant="ghost" size="icon-sm" aria-label={t("support.detail.menu")} />}>
              <MoreHorizontal aria-hidden="true" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {ticket.can_resolve ? (
                <DropdownMenuItem disabled={busy} onClick={() => void move("resolve")}>
                  {t("support.detail.resolve")}
                </DropdownMenuItem>
              ) : null}
              <DropdownMenuItem
                onClick={() => {
                  void navigator.clipboard?.writeText(`${window.location.origin}/soporte/${ticket.ticket_ref}`).then(() => toast.success(t("support.detail.copied")));
                }}
              >
                {t("support.detail.copy")}
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>

      <div className="grid min-w-0 gap-6 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <section aria-label={t("support.detail.timeline")} className="flex min-w-0 flex-col gap-4">
          <Message
            name={ticket.opened_by.is_me ? t("support.detail.you") : ticket.opened_by.name ?? t("support.list.opened.auphere")}
            when={ticket.opened_at}
            body={ticket.body}
            attachments={ticket.attachments}
            mine={ticket.opened_by.is_me}
          />
          {ticket.timeline.map((item, i) =>
            item.type === "message" ? (
              <Message
                key={item.id}
                name={item.is_me ? t("support.detail.you") : item.author_name}
                when={item.created_at}
                body={item.body}
                attachments={item.attachments}
                mine={item.is_me}
              />
            ) : item.kind === "open" ? null : (
              <EventLine key={`e-${i}`} item={item} kind={ticket.kind} locale={locale} />
            ),
          )}

          {ticket.status === "resolved" && (ticket.can_close || ticket.can_reopen) ? (
            <section aria-labelledby="support-fixed" className="flex min-w-0 flex-col gap-3 rounded-lg border border-border bg-muted px-4 py-3">
              <h2 id="support-fixed" className="text-sm font-semibold">
                {t("support.detail.resolved.question")}
              </h2>
              {ticket.auto_close_on ? (
                <p className="text-sm text-muted-foreground text-pretty">{t("support.detail.resolved.body", { date: dayText(ticket.auto_close_on, locale) })}</p>
              ) : null}
              <div className="flex flex-wrap gap-2">
                {ticket.can_reopen ? (
                  <Button type="button" variant="outline" disabled={busy} onClick={() => void move("reopen")}>
                    {t("support.detail.resolved.no")}
                  </Button>
                ) : null}
                {ticket.can_close ? (
                  <Button type="button" disabled={busy} onClick={() => void move("close")}>
                    {t("support.detail.resolved.yes")}
                  </Button>
                ) : null}
              </div>
            </section>
          ) : null}

          {ticket.shipped_url ? (
            <a href={ticket.shipped_url} target="_blank" rel="noreferrer" className="inline-flex w-fit items-center gap-1 text-sm font-medium text-primary underline-offset-3 hover:underline">
              {t("support.detail.shipped.link")} <ExternalLink className="size-4" aria-hidden="true" />
            </a>
          ) : null}

          {ticket.can_reply ? (
            <ReplyComposer ticketRef={ticket.ticket_ref} reopens={ticket.status === "waiting_on_partner" || ticket.status === "resolved"} onSent={appended} />
          ) : (
            <div className="flex min-w-0 flex-col items-start gap-3 rounded-lg border border-border px-4 py-3">
              <p className="text-sm text-muted-foreground text-pretty">{t("support.detail.closed.body")}</p>
              {support ? (
                <Button type="button" variant="outline" onClick={() => support.openNewTicket({ relatedRef: ticket.ticket_ref })}>
                  {t("support.detail.closed.new")}
                </Button>
              ) : null}
            </div>
          )}
        </section>

        <aside className="flex min-w-0 flex-col gap-4 text-sm">
          <dl className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-2">
            <dt className="text-muted-foreground">{t("support.detail.ticket")}</dt>
            <dd className="font-mono tabular-nums">{ticket.ticket_ref}</dd>
            <dt className="text-muted-foreground">{t("support.detail.kind")}</dt>
            <dd>
              {t(kindKey(ticket.kind))}
              {ticket.impact ? ` · ${t(`support.detail.impact.${ticket.impact}`)}` : ""}
            </dd>
            {ticket.client_name ? (
              <>
                <dt className="text-muted-foreground">{t("support.detail.client")}</dt>
                <dd className="min-w-0 break-words">{ticket.client_name}</dd>
              </>
            ) : null}
            <dt className="text-muted-foreground">{t("support.detail.opened")}</dt>
            <dd className="min-w-0 break-words">
              {ticket.opened_by.is_me ? t("support.detail.you") : ticket.opened_by.name ?? t("support.list.opened.auphere")} · {stampText(ticket.opened_at, locale)}
            </dd>
            {ticket.related ? (
              <>
                <dt className="sr-only">{t("support.detail.related", { ref: ticket.related.ticket_ref })}</dt>
                <dd className="col-span-2">
                  <Link href={`/soporte/${ticket.related.ticket_ref}`} className="underline underline-offset-3">
                    {t("support.detail.related", { ref: ticket.related.ticket_ref })}
                  </Link>
                </dd>
              </>
            ) : null}
            {ticket.related_from.map((r) => (
              <React.Fragment key={r.ticket_ref}>
                <dt className="sr-only">{t("support.detail.related_from", { ref: r.ticket_ref })}</dt>
                <dd className="col-span-2">
                  <Link href={`/soporte/${r.ticket_ref}`} className="underline underline-offset-3">
                    {t("support.detail.related_from", { ref: r.ticket_ref })}
                  </Link>
                </dd>
              </React.Fragment>
            ))}
          </dl>
          <ContextBox context={ticket.context} />
        </aside>
      </div>
    </div>
  );
}

function StatusPill({ ticket }: { ticket: TicketDetail }) {
  const t = useT();
  const waiting = ticket.status === "waiting_on_partner";
  return (
    <span className={cn("shrink-0 rounded-full px-3 py-1 text-xs font-medium", waiting ? "bg-primary/10 text-primary" : "bg-muted text-muted-foreground")}>
      {t(statusKey(ticket.kind, ticket.status))}
    </span>
  );
}

function Message({ name, when, body, attachments, mine }: { name: string; when: string; body: string; attachments: TicketAttachment[]; mine: boolean }) {
  const locale = useLocale();
  return (
    <article className={cn("flex min-w-0 gap-3", mine && "flex-row")}>
      <span aria-hidden="true" className="grid size-8 shrink-0 place-items-center rounded-full bg-muted text-xs font-semibold text-muted-foreground">
        {name.slice(0, 1).toUpperCase()}
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-2 rounded-lg border border-border bg-card px-4 py-3">
        <p className="flex min-w-0 flex-wrap items-baseline gap-x-2 text-sm">
          <span className="font-medium">{name}</span>
          <span className="text-xs text-muted-foreground">{stampText(when, locale)}</span>
        </p>
        <p className="min-w-0 text-sm break-words whitespace-pre-wrap text-pretty">{body}</p>
        {attachments.length ? (
          <ul className="flex min-w-0 flex-wrap gap-2">
            {attachments.map((a) => (
              <li key={a.id} className="min-w-0">
                <AttachmentView attachment={a} />
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </article>
  );
}

function AttachmentView({ attachment }: { attachment: TicketAttachment }) {
  const t = useT();
  const [broken, setBroken] = React.useState(false);
  if (!attachment.available || broken) {
    return (
      <p className="flex max-w-80 items-start gap-2 rounded-md border border-dashed border-border px-3 py-2 text-xs text-muted-foreground text-pretty">
        <ImageOff className="mt-1 size-4 shrink-0" aria-hidden="true" />
        {t(attachment.available ? "support.detail.attachment.broken" : "support.detail.attachment.gone")}
      </p>
    );
  }
  const src = `/api/support/attachments/${attachment.id}`;
  return (
    <a href={src} target="_blank" rel="noreferrer" aria-label={t("support.detail.attachment.open", { name: attachment.filename })} className="block rounded-md outline-none focus-visible:ring-2 focus-visible:ring-ring">
      {/* eslint-disable-next-line @next/next/no-img-element -- bytes served with the session by our own route */}
      <img
        src={src}
        alt={attachment.filename}
        width={attachment.width}
        height={attachment.height}
        loading="lazy"
        onError={() => setBroken(true)}
        className="h-32 w-auto max-w-full rounded-md border border-border object-contain"
      />
    </a>
  );
}

function EventLine({ item, kind, locale }: { item: Extract<TicketTimelineItem, { type: "event" }>; kind: TicketDetail["kind"]; locale: "es" | "en" }) {
  const t = useT();
  let text: string;
  if (item.kind === "status" && item.to_status) {
    const status = t(statusKey(kind, item.to_status));
    text = item.actor_name ? t("support.detail.event.status.by", { name: item.actor_name, status }) : t("support.detail.event.status", { status });
  } else if (item.kind === "reminder") {
    text = t("support.detail.event.reminder");
  } else {
    text = t("support.detail.event.link", { ref: "" });
  }
  return (
    <p className="flex min-w-0 items-center gap-2 text-xs text-muted-foreground">
      <span aria-hidden="true" className="h-px min-w-4 flex-1 bg-border" />
      {/* Shrinks and wraps on a phone instead of running off the edge. */}
      <span className="min-w-0 text-center text-pretty">
        {text} · {stampText(item.created_at, locale)}
      </span>
      <span aria-hidden="true" className="h-px min-w-4 flex-1 bg-border" />
    </p>
  );
}

function ContextBox({ context }: { context: TicketDetail["context"] }) {
  const t = useT();
  const rows: [string, string | null | undefined][] = [
    [t("support.new.context.page"), context.path],
    [t("support.new.context.browser"), [context.browser, context.viewport].filter(Boolean).join(" · ")],
    [t("support.new.context.language"), [context.language, context.timezone].filter(Boolean).join(" · ")],
  ];
  const shown = rows.filter(([, v]) => v);
  if (!shown.length) return null;
  return (
    <section aria-labelledby="support-context" className="flex min-w-0 flex-col gap-2 rounded-lg bg-muted px-4 py-3 text-xs">
      <h2 id="support-context" className="text-sm font-medium">
        {t("support.detail.context")}
      </h2>
      <dl className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
        {shown.map(([label, value]) => (
          <React.Fragment key={label}>
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="min-w-0 break-words">{value}</dd>
          </React.Fragment>
        ))}
      </dl>
    </section>
  );
}

type PendingImage = { id: string; name: string; status: "uploading" | "ready" | "error"; uploadId?: string };

function ReplyComposer({ ticketRef, reopens, onSent }: { ticketRef: string; reopens: boolean; onSent: (item: TicketTimelineItem) => void }) {
  const t = useT();
  const [text, setText] = React.useState("");
  const [images, setImages] = React.useState<PendingImage[]>([]);
  const [error, setError] = React.useState<"empty" | "failed" | null>(null);
  const [sending, setSending] = React.useState(false);
  const boxRef = React.useRef<HTMLTextAreaElement>(null);
  const uploading = images.some((i) => i.status === "uploading");

  async function add(files: File[]) {
    const room = MAX_IMAGES - images.length;
    for (const file of files.slice(0, Math.max(room, 0))) {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      setImages((prev) => [...prev, { id, name: file.name || "captura.png", status: "uploading" }]);
      try {
        const normalized = await normalizeImage(file);
        const out = await uploadSupportImage(normalized.blob, file.name || "captura.png");
        setImages((prev) => prev.map((i) => (i.id === id ? (out.ok ? { ...i, status: "ready", uploadId: out.upload.id } : { ...i, status: "error" }) : i)));
      } catch {
        setImages((prev) => prev.map((i) => (i.id === id ? { ...i, status: "error" } : i)));
      }
    }
  }

  async function send(event: React.FormEvent) {
    event.preventDefault();
    if (!text.trim()) {
      setError("empty");
      boxRef.current?.focus();
      return;
    }
    setSending(true);
    setError(null);
    const res = await settleAction(replyTicketAction({
      ref: ticketRef,
      body: text.trim(),
      upload_ids: images.filter((i) => i.status === "ready" && i.uploadId).map((i) => i.uploadId!),
    }));
    setSending(false);
    if (!res.ok) {
      actionErrorText(res, t);
      setError("failed");
      return;
    }
    setText("");
    setImages([]);
    onSent(res.data);
  }

  return (
    <form
      noValidate
      onSubmit={send}
      onPaste={(e) => {
        const files = Array.from(e.clipboardData?.files ?? []).filter((f) => f.type.startsWith("image/"));
        if (files.length) {
          e.preventDefault();
          void add(files);
        }
      }}
      className="flex min-w-0 flex-col gap-3 rounded-lg border border-border px-4 py-3"
    >
      <Field label={t("support.detail.reply.label")} hint={reopens ? t("support.detail.reply.reopens") : undefined} error={error === "empty" ? t("support.detail.reply.error.empty") : undefined}>
        {(a11y) => (
          <Textarea
            {...a11y}
            ref={boxRef}
            rows={4}
            value={text}
            maxLength={5000}
            placeholder={t("support.detail.reply.placeholder")}
            onChange={(e) => {
              setText(e.target.value);
              if (error === "empty") setError(null);
            }}
          />
        )}
      </Field>
      {images.length ? (
        <ul className="flex min-w-0 flex-col gap-1">
          {images.map((img) => (
            <li key={img.id} className="flex min-w-0 items-center gap-2 text-xs">
              <span className="min-w-0 flex-1 truncate">
                {img.status === "uploading" ? t("support.new.images.uploading", { name: img.name }) : img.name}
              </span>
              {img.status === "error" ? (
                <span role="alert" className="text-destructive">
                  {t("support.new.images.error.failed", { name: img.name })}
                </span>
              ) : null}
              <Button type="button" variant="ghost" size="icon-sm" aria-label={t("support.new.images.remove", { name: img.name })} onClick={() => setImages((prev) => prev.filter((i) => i.id !== img.id))}>
                <X aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
      {error === "failed" ? (
        <p role="alert" className="text-sm text-destructive text-pretty">
          {t("support.detail.reply.error")}
        </p>
      ) : null}
      <div className="flex justify-end">
        <Button type="submit" disabled={sending || uploading}>
          {t("support.detail.reply.send")}
        </Button>
      </div>
    </form>
  );
}
