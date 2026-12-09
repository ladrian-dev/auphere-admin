"use client";

import { ArrowLeft, ExternalLink, Link as LinkIcon } from "lucide-react";
import * as React from "react";

import { Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@nexus/ui";

import { useT } from "@/i18n/client";
import type { PendingOwnerLink } from "@/lib/backend/channel-config-types";

/** El paso del modal: elegir cómo se conecta, o el enlace para el dueño. */
export type ConnectStage = "method" | "link";

/** What the link stage renders: the owner's link panel, told what happened. */
export type ConnectLinkPanel = (on: { onCreated: (pending: PendingOwnerLink) => void; onDone: () => void }) => React.ReactNode;

/**
 * «Conectar {canal}», one flow for every Meta channel (AU-1, 2026-12-04: the
 * owner's link for Instagram and Messenger was a line under the channel grid,
 * out of sight; WhatsApp asked first). Two stages, as the approved prototype
 * (`agente.md` §10.1):
 *
 * - «método»: what the channel lets you choose (`children`: WhatsApp's modes,
 *   Instagram's way in), the line «¿No tienes la cuenta de Meta del negocio?
 *   Compartir un enlace», and «Cancelar» / «Conectar», which opens Meta.
 * - «enlace»: the owner's link panel (`link`), with «Atrás» until a link exists.
 *
 * The channel decides what «Conectar» does (`onConnect`); this only draws the
 * steps, so a new channel gets the same dialog and not a second one.
 */
export function ConnectMethodDialog({
  stage,
  onStage,
  slot,
  title,
  description,
  linkDescription,
  canConnect,
  onConnect,
  link,
  children,
}: {
  stage: ConnectStage | null;
  onStage: (stage: ConnectStage | null) => void;
  /** `data-slot` of the dialog, for the pages and tests that look for it. */
  slot: string;
  title: string;
  description: string;
  /** What the owner does with the link («El dueño abre el enlace en su teléfono…»). */
  linkDescription: string;
  /** False when nothing this console has enabled can open Meta: no «Conectar». */
  canConnect: boolean;
  /** Closes the dialog first; Meta's window and its veil are the channel's. */
  onConnect: () => void;
  link: ConnectLinkPanel;
  /** The method step's choices, and any callout above them. */
  children?: React.ReactNode;
}) {
  const t = useT();
  const [linkCreated, setLinkCreated] = React.useState(false);

  function go(next: ConnectStage | null) {
    setLinkCreated(false);
    onStage(next);
  }

  return (
    <Dialog open={stage !== null} onOpenChange={(open) => !open && go(null)}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] gap-5 overflow-y-auto p-6 sm:max-w-140" data-slot={slot}>
        {stage === "link" ? (
          <>
            <DialogHeader>
              <DialogTitle className="text-xl leading-tight font-semibold">{t("channels.proto.link.title")}</DialogTitle>
              <DialogDescription className="max-w-prose text-pretty">{linkDescription}</DialogDescription>
            </DialogHeader>
            {link({ onCreated: () => setLinkCreated(true), onDone: () => go(null) })}
            {linkCreated ? null : (
              <DialogFooter className="-mx-6 -mb-6 px-6 py-4 sm:justify-start">
                <Button variant="ghost" onClick={() => go("method")}>
                  <ArrowLeft aria-hidden="true" />
                  {t("channels.proto.link.back")}
                </Button>
              </DialogFooter>
            )}
          </>
        ) : (
          <>
            <DialogHeader>
              <DialogTitle className="text-xl leading-tight font-semibold">{title}</DialogTitle>
              <DialogDescription className="max-w-prose text-pretty">{description}</DialogDescription>
            </DialogHeader>
            {children}
            <div className="flex min-w-0 items-start gap-3 rounded-lg bg-muted px-4 py-3 text-sm" data-slot="connect-share">
              <LinkIcon aria-hidden="true" className="mt-1 size-4 shrink-0 text-muted-foreground" />
              <p className="min-w-0 text-pretty text-muted-foreground">
                <span className="font-medium text-foreground">{t("channels.proto.connect.share.lead")}</span> {t("channels.proto.connect.share.body")}{" "}
                <button
                  type="button"
                  onClick={() => go("link")}
                  className="cursor-pointer rounded-sm font-medium text-primary-text underline underline-offset-4 outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {t("channels.proto.connect.share")}
                </button>
              </p>
            </div>
            <DialogFooter className="-mx-6 -mb-6 px-6 py-4 sm:items-center sm:justify-between">
              <p className="flex items-center gap-2 text-xs text-muted-foreground">
                <ExternalLink aria-hidden="true" className="size-3" />
                {t("channels.proto.connect.opens")}
              </p>
              <div className="flex flex-wrap justify-end gap-2">
                <Button variant="ghost" onClick={() => go(null)}>
                  {t("common.cancel")}
                </Button>
                {canConnect ? (
                  <Button
                    onClick={() => {
                      go(null);
                      onConnect();
                    }}
                  >
                    {t("channels.proto.connect.go")}
                  </Button>
                ) : null}
              </div>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
