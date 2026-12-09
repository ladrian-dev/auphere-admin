"use client";

import Link from "next/link";
import { Plus } from "lucide-react";
import * as React from "react";

import { Button, Callout, EmptyState, buttonVariants } from "@nexus/ui";

import {
  archivePartnerStaffAction,
  createPartnerStaffAction,
  disconnectPartnerStaffCalendarAction,
  partnerStaffCalendarLinkAction,
  refreshPartnerStaffCalendarAction,
  revokePartnerStaffCalendarLinkAction,
  updatePartnerStaffAction,
} from "@/app/(console)/clients/[ref]/business/reservas-actions";
import { ReservasSettingsActionsProvider, type ReservasSettingsActions } from "@/components/reservas/settings/actions-context";
import { ReservasPiecesProvider } from "@/components/reservas/settings/data-provider";
import { StaffDialog, TeamSection } from "@/components/reservas/settings/services-settings";
import { StaffCalendarsSection } from "@/components/reservas/settings/staff-calendars";
import { useT } from "@/i18n/client";
import type { SectionState } from "@/lib/backend/business-sections";
import type { ReservasSettings, StaffMember } from "@/lib/backend/reservas";
import { settleAction } from "@/lib/settle-action";

import { SectionError, SectionFrame, useReportState } from "./section-frame";

/**
 * Negocio › Equipo (spec 097, historia 1; requisitos 1.1, 1.3, 2.1 y 1.4): the
 * client's team, with the same pieces as its own console — «Equipo y horarios»
 * and the row of each one's calendar — and the partner's actions, bound to this
 * client. Only with Reservas on, in Servicios (the page decides).
 *
 * - Empty: «Añadir profesional» and why it is needed: without anyone, the
 *   agent has no slots.
 * - The analyst sees it all without a control: nothing is injected for them.
 * - The calendar row (decision 4): the state and the account, «Enviar enlace»,
 *   «Anular», «Copiar de nuevo» and «Desconectar»; never «Ir a Google» nor
 *   «Elegir calendario».
 * - `staff: null` or `settings: null`: the team, or Reservas, could not be
 *   read; it says so and lets retry.
 */
export function TeamBusinessSection({
  refId,
  canWrite,
  staff,
  settings,
  pending = false,
  onRefresh,
  onRetry,
  onStateChange,
}: {
  refId: string;
  canWrite: boolean;
  staff: StaffMember[] | null;
  /** The settings of Reservas (`GET …/settings`): the time zone, the hour format, the business's week. */
  settings: ReservasSettings | null;
  /** A re-read is on its way. */
  pending?: boolean;
  /** After a change: read the team (and what depends on it) again. */
  onRefresh: () => void;
  /** «Reintentar» when the team could not be read. */
  onRetry: () => void;
  onStateChange?: (state: SectionState) => void;
}) {
  const t = useT();
  const [adding, setAdding] = React.useState(false);
  useReportState(staff !== null && staff.length > 0 ? "complete" : "pending", onStateChange);
  // Handed over as values, so the lint rule does not see them: each call is
  // settled here, and again where the piece makes it.
  const actions = React.useMemo<ReservasSettingsActions>(
    () =>
      canWrite
        ? {
            createStaff: (input) => settleAction(createPartnerStaffAction({ ref: refId, ...input })),
            updateStaff: (input) => settleAction(updatePartnerStaffAction({ ref: refId, ...input })),
            archiveStaff: (input) => settleAction(archivePartnerStaffAction({ ref: refId, ...input })),
            // Decision 4: the link, voiding it, disconnecting and looking — never «Ir a Google» nor choosing.
            linkStaffCalendar: (input) => settleAction(partnerStaffCalendarLinkAction({ ref: refId, ...input })),
            revokeStaffCalendarLink: (input) => settleAction(revokePartnerStaffCalendarLinkAction({ ref: refId, ...input })),
            disconnectStaffCalendar: (input) => settleAction(disconnectPartnerStaffCalendarAction({ ref: refId, ...input })),
            refreshStaffCalendar: (input) => settleAction(refreshPartnerStaffCalendarAction({ ref: refId, ...input })),
          }
        : {},
    [refId, canWrite],
  );

  return (
    <SectionFrame id="business-team" title={t("business.team.title")} canWrite={canWrite}>
      {staff === null || settings === null ? (
        <SectionError onRetry={onRetry} />
      ) : (
        <ReservasSettingsActionsProvider value={actions}>
          <ReservasPiecesProvider settings={settings} staff={staff} refresh={onRefresh}>
            <div aria-busy={pending || undefined} className="grid min-w-0 gap-4">
              {staff.length === 0 ? (
                <EmptyState
                  className="py-10"
                  title={t("business.team.empty.title")}
                  description={t("business.team.empty.body")}
                  readonly={!canWrite}
                  action={
                    canWrite ? (
                      <Button type="button" size="sm" onClick={() => setAdding(true)}>
                        <Plus aria-hidden="true" />
                        {t("business.team.add")}
                      </Button>
                    ) : undefined
                  }
                />
              ) : (
                <>
                  <TeamSection headingLevel={3} flat />
                  <div className="min-w-0 border-t border-border pt-4">
                    <StaffCalendarsSection headingLevel={3} flat />
                  </div>
                </>
              )}
              {adding ? <StaffDialog member={null} onClose={() => setAdding(false)} /> : null}
            </div>
          </ReservasPiecesProvider>
        </ReservasSettingsActionsProvider>
      )}
    </SectionFrame>
  );
}

/**
 * Reservas is off (spec 097, 1.2): no Equipo nor Reservas, and it says where it
 * is turned on and who can. Who can manage Acceso gets the way there.
 */
export function ReservasOffNotice({ refId, canManageAccess }: { refId: string; canManageAccess: boolean }) {
  const t = useT();
  return (
    <Callout
      tone="info"
      title={t("business.reservas.off.title")}
      action={
        canManageAccess ? (
          <Link href={`/clients/${encodeURIComponent(refId)}/access`} className={buttonVariants({ variant: "outline", size: "xs" })}>
            {t("business.reservas.off.link")}
          </Link>
        ) : undefined
      }
    >
      <p className="text-pretty">{t("business.reservas.off.body")}</p>
    </Callout>
  );
}
