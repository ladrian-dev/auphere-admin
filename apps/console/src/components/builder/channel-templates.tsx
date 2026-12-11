"use client";

import * as React from "react";

import { listTemplatesAction } from "@/app/(console)/clients/[ref]/channels/actions";
import { TemplatesSection } from "@/components/channels/templates-section";
import { useT } from "@/i18n/client";
import type { TemplateList } from "@/lib/backend/channels";
import { settleAction } from "@/lib/settle-action";

export type TemplateListState = {
  list: TemplateList | null;
  error: string | null;
  loading: boolean;
  /** Ask Meta again: after a create, a delete or an edit. */
  reload: () => void;
};

/**
 * The number's templates, asked to Meta once for the whole page (spec 095,
 * 2.4): the templates table and the escalation notice read the same list, so
 * they cannot say two different things about `alert_escalation_v1`.
 */
export function useTemplateList(refId: string, enabled: boolean): TemplateListState {
  const t = useT();
  const [state, setState] = React.useState<Omit<TemplateListState, "reload">>({ list: null, error: null, loading: enabled });
  // Bumped after a create or a delete: the effect reads the list again.
  const [version, setVersion] = React.useState(0);

  React.useEffect(() => {
    if (!enabled) return;
    let alive = true;
    void settleAction(listTemplatesAction({ ref: refId }))
      .catch(() => null)
      .then((res) => {
        if (!alive) return;
        if (res?.ok) setState({ list: res.data, error: null, loading: false });
        else setState({ list: null, error: t("common.error.backend"), loading: false });
      });
    return () => {
      alive = false;
    };
  }, [refId, enabled, t, version]);

  const reload = React.useCallback(() => setVersion((v) => v + 1), []);
  return { ...state, reload };
}

/**
 * The WhatsApp templates on the number's page (QA 2026-10-30): the same
 * list, composer and delete as the client's channels page, which no tab of
 * the v2 console leads to — so a partner (or Meta's reviewer) connects,
 * configures and creates a template without leaving the agent. The list comes
 * from `useTemplateList`, loaded after the page because it asks Meta.
 */
export function ChannelTemplates({ refId, manage, templates }: { refId: string; manage: boolean; templates: TemplateListState }) {
  const t = useT();

  if (templates.loading && templates.list === null && templates.error === null) {
    return (
      <div id="canal-plantillas" className="min-w-0 scroll-mt-24 rounded-md border border-border bg-card p-4 text-sm text-muted-foreground sm:p-6" aria-busy="true">
        {t("tpl.loading")}
      </div>
    );
  }
  return (
    <div className="min-w-0 rounded-md border border-border bg-card p-4 sm:p-6" data-slot="channel-templates">
      <TemplatesSection refId={refId} list={templates.list} error={templates.error} manage={manage} onChanged={templates.reload} sectionId="canal-plantillas" headingLevel={3} />
    </div>
  );
}
