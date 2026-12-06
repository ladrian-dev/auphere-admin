"use client";

import * as React from "react";

import { Button, Callout } from "@nexus/ui";

import { TemplateComposer, TemplateEditDialog } from "@/components/channels/template-composer";
import { useT } from "@/i18n/client";
import type { MessageKey } from "@/i18n/messages";
import type { TemplateRow } from "@/lib/backend/channels";

import type { TemplateListState } from "./channel-templates";
import { ESCALATION_DRAFT, ESCALATION_TEMPLATE, ESCALATION_VARIABLES, escalationTemplateState, type EscalationTemplateState } from "./escalation-template";

type Problem = Exclude<EscalationTemplateState["kind"], "fits">;

const TITLE: Record<Problem, MessageKey> = {
  unknown: "builder.channel.notice.unknown.title",
  missing: "builder.channel.notice.missing.title",
  pending: "builder.channel.notice.pending.title",
  rejected: "builder.channel.notice.rejected.title",
  paused: "builder.channel.notice.paused.title",
  wrong_shape: "builder.channel.notice.shape.title",
};

const BODY: Record<Problem, MessageKey> = {
  unknown: "builder.channel.notice.unknown",
  missing: "builder.channel.notice.missing",
  pending: "builder.channel.notice.pending",
  rejected: "builder.channel.notice.rejected",
  paused: "builder.channel.notice.paused",
  wrong_shape: "builder.channel.notice.shape",
};

/**
 * La plantilla de aviso, en la sección de escalado (spec 095, requisito 2).
 * Una alerta en línea, no un modal: no impide guardar ni se descarta mientras
 * la plantilla no esté aprobada con la forma del aviso. Lee la misma lista que
 * la tabla de plantillas (2.4) y, mientras no llega, lo que dice la API
 * (`notify_from`): sin lista no se ofrece crear (3.5). Una sola por canal.
 */
export function EscalationNotice({
  refId,
  templates,
  notifyFrom,
  canCreate,
}: {
  refId: string;
  templates: TemplateListState;
  /** Lo que dice la API: `channel` si el aviso saldrá de este número. */
  notifyFrom: string;
  /** Quien puede crear plantillas (2.6); sin permiso, la alerta va sin acción. */
  canCreate: boolean;
}) {
  const t = useT();
  const [creating, setCreating] = React.useState(false);
  const [fixing, setFixing] = React.useState<TemplateRow | null>(null);
  const confirmed = notifyFrom === "channel";
  const ready = (
    <p className="text-sm text-pretty" data-slot="notify-from">
      {t("builder.channel.notify.channel")}
    </p>
  );

  if (templates.loading && templates.list === null && templates.error === null) {
    return confirmed ? (
      ready
    ) : (
      <p className="text-sm text-muted-foreground" role="status" aria-busy="true" data-slot="notify-from">
        {t("builder.channel.notice.checking")}
      </p>
    );
  }

  const state = escalationTemplateState(templates.error ? null : templates.list);
  // Sin lista, manda lo que dice la API: si el aviso sale, no hay nada que contar.
  if ((state.kind === "fits" || state.kind === "unknown") && confirmed) return ready;
  if (state.kind === "fits") {
    // Meta la aprobó, pero aún no nos llegó su aviso: el envío espera a ese aviso.
    return (
      <div data-slot="escalation-notice">
        <Callout tone="info" title={t("builder.channel.notice.unconfirmed.title")}>
          {t("builder.channel.notice.unconfirmed")}
        </Callout>
      </div>
    );
  }

  const row = "row" in state ? state.row : null;
  const editable = row !== null && !row.edit_blocker && Boolean(row.version) && Boolean(row.draft);
  const fixable = state.kind === "rejected" || state.kind === "paused" || state.kind === "wrong_shape";
  const tone = state.kind === "pending" ? "info" : "warning";

  let action: React.ReactNode = null;
  let after: React.ReactNode = null;
  if (state.kind === "missing") {
    if (canCreate) {
      action = (
        <Button type="button" size="sm" onClick={() => setCreating(true)}>
          {t("builder.channel.notice.create")}
        </Button>
      );
    } else after = t("builder.channel.notice.noPermission");
  } else if (fixable && row) {
    if (!editable) after = t("builder.channel.notice.locked");
    else if (canCreate) {
      action = (
        <Button type="button" size="sm" variant="outline" onClick={() => setFixing(row)}>
          {t("builder.channel.notice.fix")}
        </Button>
      );
    } else after = t("builder.channel.notice.noPermission");
  } else if (state.kind === "unknown" && templates.error) {
    action = (
      <Button type="button" size="sm" variant="outline" onClick={templates.reload}>
        {t("builder.channel.notice.retry")}
      </Button>
    );
  }

  return (
    <div data-slot="escalation-notice">
      <Callout tone={tone} title={t(TITLE[state.kind])} action={action}>
        <p>{t(BODY[state.kind], { name: ESCALATION_TEMPLATE })}</p>
        {state.kind === "rejected" && row?.rejection_reason ? (
          <p className="mt-1 break-words">{t("builder.channel.notice.reason", { reason: row.rejection_reason })}</p>
        ) : null}
        {after ? <p className="mt-1">{after}</p> : null}
      </Callout>
      {canCreate ? (
        <TemplateComposer
          refId={refId}
          open={creating}
          onOpenChange={setCreating}
          onCreated={templates.reload}
          initial={ESCALATION_DRAFT}
          title={t("builder.channel.notice.create")}
          intro={t("builder.channel.notice.composer.intro")}
          identityLocked
          categoryLocked
          systemVariables={ESCALATION_VARIABLES}
        />
      ) : null}
      {fixing ? (
        <TemplateEditDialog
          key={fixing.version ?? fixing.language}
          refId={refId}
          row={fixing}
          open
          onClose={() => setFixing(null)}
          onSaved={() => {
            setFixing(null);
            templates.reload();
          }}
          onReload={() => {
            setFixing(null);
            templates.reload();
          }}
        />
      ) : null}
    </div>
  );
}
