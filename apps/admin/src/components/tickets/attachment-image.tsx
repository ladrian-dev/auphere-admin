"use client";

import { ImageOff } from "lucide-react";
import { useState } from "react";

import type { AdminTicketAttachment } from "@/lib/backend";

/**
 * Spec 087 (2.4, 13.1) — an image of a ticket, through the panel's own route
 * (the session decides; the API re-checks). A plain `<img>`: Next's optimizer
 * would fetch it without the operator's cookie. Its two partial states: deleted
 * by retention, or it failed to load.
 */
export function AttachmentImage({ attachment }: { attachment: AdminTicketAttachment }) {
  const [failed, setFailed] = useState(false);
  const src = `/api/tickets/attachments/${attachment.id}`;

  if (!attachment.available || failed) {
    return (
      <div className="flex max-w-xs min-w-0 items-start gap-2 rounded-md border border-dashed border-border px-3 py-2 text-sm text-muted-foreground">
        <ImageOff aria-hidden="true" className="mt-px size-4 shrink-0" />
        <p className="min-w-0 text-pretty break-words">
          {attachment.available
            ? `No se pudo cargar ${attachment.filename}. Vuelve a cargar la página para intentarlo.`
            : "Esta captura ya no está: las borramos 90 días después de cerrar el ticket."}
        </p>
      </div>
    );
  }

  return (
    <a
      href={src}
      target="_blank"
      rel="noopener noreferrer"
      className="block w-fit max-w-full rounded-md outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={src}
        alt={attachment.filename}
        width={attachment.width}
        height={attachment.height}
        loading="lazy"
        decoding="async"
        onError={() => setFailed(true)}
        className="h-auto max-h-48 w-auto max-w-full rounded-md border border-border bg-muted object-contain"
      />
      <span className="sr-only"> (se abre en una pestaña nueva)</span>
    </a>
  );
}
