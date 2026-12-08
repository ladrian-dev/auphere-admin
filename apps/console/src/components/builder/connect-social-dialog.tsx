"use client";

import * as React from "react";

import { cn } from "@nexus/ui";

import type { MetaSocialVia } from "@/components/channels/meta-social-connect";
import { useT } from "@/i18n/client";
import type { MessageKey } from "@/i18n/messages";
import type { PendingOwnerLink } from "@/lib/backend/channel-config-types";
import type { MetaSocialKind, MetaSocialOffer } from "@/lib/backend/channels";

import { ConnectMethodDialog, type ConnectStage } from "./connect-method-dialog";
import { OwnerLinkPanel, type OwnerLinkActions } from "./owner-link-panel";

/** Instagram's ways in (spec 081): with the linked Page first, as the API recommends. */
const WAYS = [
  ["page", "ch.social.how.page", "ch.social.how.page.help"],
  ["default", "ch.social.how.instagram", "ch.social.how.instagram.help"],
] as const satisfies readonly (readonly [MetaSocialVia, MessageKey, MessageKey])[];

/**
 * «Conectar Instagram» / «Conectar Messenger» from the agent: the same dialog
 * as «Conectar WhatsApp» (`ConnectMethodDialog`, AU-1, 2026-12-04; spec 085
 * R1, «el mismo flujo que WhatsApp»). In the method step, Instagram with its
 * Page configuration asks how the business signs in (spec 081, 1.2), and
 * «Conectar» opens Meta with that way; Messenger has nothing to choose. «Compartir
 * un enlace» leads to the owner's link for that channel.
 */
export function ConnectSocial({
  kind,
  offer,
  refId,
  agentId,
  clientName,
  fromPhone,
  stage,
  onStage,
  onConnect,
  onLinkCreated,
  ownerLinkActions,
}: {
  /** The channel being connected; `null` while the dialog is closed. */
  kind: MetaSocialKind | null;
  offer: MetaSocialOffer | null;
  refId: string;
  agentId: string;
  clientName: string | null;
  fromPhone: boolean;
  stage: ConnectStage | null;
  onStage: (stage: ConnectStage | null) => void;
  onConnect: (kind: MetaSocialKind, via: MetaSocialVia) => void;
  onLinkCreated: (kind: MetaSocialKind, pending: PendingOwnerLink) => void;
  ownerLinkActions?: OwnerLinkActions;
}) {
  const t = useT();
  const id = React.useId();
  const entry = kind ? (offer?.channels.find((c) => c.kind === kind) ?? null) : null;
  const ways = kind === "instagram" && entry?.page_config_id;
  const [via, setVia] = React.useState<MetaSocialVia>("page");
  const channel = kind ?? "instagram";
  const body = clientName
    ? t(`channels.proto.connect.${channel}.body` as MessageKey, { name: clientName })
    : t(`channels.proto.connect.${channel}.body.noName` as MessageKey);

  return (
    <ConnectMethodDialog
      stage={kind && entry ? stage : null}
      onStage={onStage}
      slot={`connect-${channel}`}
      title={t(`ch.social.connect.${channel}` as MessageKey)}
      description={body}
      linkDescription={t(`ch.link.body.${channel}` as MessageKey)}
      canConnect={entry !== null}
      onConnect={() => kind && onConnect(kind, ways ? via : "default")}
      link={(on) =>
        kind ? (
          <OwnerLinkPanel
            bare
            refId={refId}
            agentId={agentId}
            channel={kind}
            pending={null}
            canWrite
            fromPhone={fromPhone}
            actions={ownerLinkActions}
            onCreated={(pending) => {
              on.onCreated(pending);
              onLinkCreated(kind, pending);
            }}
            onDone={on.onDone}
          />
        ) : null
      }
    >
      {ways ? (
        <fieldset className="grid min-w-0 gap-3">
          <legend className="mb-1 text-sm font-medium">{t("ch.social.how.title")}</legend>
          {WAYS.map(([value, title, help]) => (
            <label
              key={value}
              className={cn(
                "flex min-w-0 cursor-pointer items-start gap-3 rounded-lg border border-input bg-card p-4 transition-[border-color,box-shadow] duration-150 has-checked:border-primary has-checked:ring-1 has-checked:ring-primary has-focus-visible:ring-2 has-focus-visible:ring-ring motion-reduce:transition-none",
              )}
            >
              <input
                type="radio"
                name={`${id}-via`}
                value={value}
                checked={via === value}
                onChange={() => setVia(value)}
                className="mt-1 size-4 shrink-0 accent-primary"
              />
              <span className="grid min-w-0 gap-1">
                <span className="font-medium">{t(title)}</span>
                <span className="text-sm text-pretty text-muted-foreground">{t(help)}</span>
              </span>
            </label>
          ))}
        </fieldset>
      ) : null}
    </ConnectMethodDialog>
  );
}
