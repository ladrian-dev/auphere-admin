"use client";

import * as React from "react";

import {
  createPartnerBlockAction,
  partnerTemplatesAction,
  patchPartnerSettingsAction,
  removePartnerBlockAction,
} from "@/app/(console)/clients/[ref]/business/reservas-actions";
import { ReservasSettingsActionsProvider, type ReservasSettingsActions } from "@/components/reservas/settings/actions-context";
import { BlocksSection, CapacityNumbers, ConfirmationSection, ScheduleSection } from "@/components/reservas/settings/capacity-settings";
import { ReservasPiecesProvider } from "@/components/reservas/settings/data-provider";
import { ReservasTemplatesSection } from "@/components/reservas/settings/reservas-templates";
import { Reminders } from "@/components/reservas/settings/services-settings";
import { AgentNoticeSettings, PieceLayoutProvider, WaitlistSettings } from "@/components/reservas/settings/shared-sections";
import { useT } from "@/i18n/client";
import type { SectionState } from "@/lib/backend/business-sections";
import { settleAction } from "@/lib/settle-action";

import type { ReservasRead } from "./reservas-model";
import { SectionError, SectionFrame, useReportState } from "./section-frame";

const LAYOUT = { headingLevel: 3, flat: true } as const;

/**
 * Negocio › Reservas (spec 097, historia 2; requisitos 1.1, 1.4, 4, 5 y 6): the
 * settings of the client's Reservas, with the same pieces as its own console
 * and the partner's actions, bound to this client. Only with Reservas on (the
 * page decides), in either mode:
 *
 * - Servicios: the agent's notice, the waitlist, the reminders and the templates;
 * - Aforo: the capacity, the booking hours, the confirmation, the agent's
 *   notice, the waitlist, the templates and the blocks.
 *
 * Not here: the business's week (Negocio › Horario edits it), the team (its
 * own section), the services (Negocio › Servicios), the mode (Acceso, 1.5), and
 * nothing of bookings, the waitlist's people nor offers (spec 11.1).
 *
 * The analyst gets only the read of the templates: every piece then shows its
 * values without a control (1.3). A 412 says someone changed them and offers to
 * reload, keeping what was written (4.3): reloading is `onRefresh`.
 */
export function ReservasBusinessSection({
  refId,
  canWrite,
  read,
  pending = false,
  onRefresh,
  onRetry,
  onStateChange,
}: {
  refId: string;
  canWrite: boolean;
  /** Off is never mounted: the page shows where it is turned on instead. */
  read: Exclude<ReservasRead, { state: "off" }>;
  pending?: boolean;
  /** After a change, or on «Recargar»: read Reservas again. */
  onRefresh: () => void;
  onRetry: () => void;
  onStateChange?: (state: SectionState) => void;
}) {
  const t = useT();
  useReportState(read.state === "error" ? "pending" : "complete", onStateChange);
  // Handed over as values, so the lint rule does not see them: each call is
  // settled here, and again where the piece makes it.
  const actions = React.useMemo<ReservasSettingsActions>(() => {
    const templates = () => settleAction(partnerTemplatesAction({ ref: refId }));
    if (!canWrite) return { templates };
    return {
      templates,
      patchSettings: (input) => settleAction(patchPartnerSettingsAction({ ref: refId, ...input })),
      createBlock: (input) => settleAction(createPartnerBlockAction({ ref: refId, ...input })),
      removeBlock: (input) => settleAction(removePartnerBlockAction({ ref: refId, ...input })),
    };
  }, [refId, canWrite]);

  return (
    <SectionFrame id="business-reservas" title={t("business.reservas.title")} canWrite={canWrite}>
      {read.state === "error" ? (
        <SectionError onRetry={onRetry} />
      ) : (
        <ReservasSettingsActionsProvider value={actions}>
          <ReservasPiecesProvider
            settings={read.settings}
            staff={read.state === "services" ? read.staff : null}
            blocks={read.state === "capacity" ? read.blocks : null}
            refresh={onRefresh}
          >
            <PieceLayoutProvider value={LAYOUT}>
              <div aria-busy={pending || undefined} className="grid min-w-0 gap-4 *:min-w-0 [&>*+*]:border-t [&>*+*]:border-border [&>*+*]:pt-4">
                {read.state === "services" ? (
                  <>
                    <AgentNoticeSettings />
                    <WaitlistSettings />
                    <Reminders />
                    <ReservasTemplatesSection />
                  </>
                ) : (
                  <>
                    {/* A new version (saved here or elsewhere) starts the drafts from what is true now. */}
                    <CapacityNumbers key={`n${read.settings.version}`} />
                    <ScheduleSection key={`s${read.settings.version}`} />
                    <ConfirmationSection />
                    <AgentNoticeSettings />
                    <WaitlistSettings />
                    <ReservasTemplatesSection />
                    <BlocksSection />
                  </>
                )}
              </div>
            </PieceLayoutProvider>
          </ReservasPiecesProvider>
        </ReservasSettingsActionsProvider>
      )}
    </SectionFrame>
  );
}
