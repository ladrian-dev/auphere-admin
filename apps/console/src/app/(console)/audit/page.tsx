import { Download } from "lucide-react";
import { redirect } from "next/navigation";

import { Button, EmptyState, PageHeader } from "@nexus/ui";

import { pageTitle } from "@/i18n/metadata";
import { getT } from "@/i18n/server";
import { backendFor } from "@/lib/backend";
import { can, requirePartnerPrincipal } from "@/lib/principal";

import { auditQuery, readFilters, type AuditFilterState } from "@/components/audit/audit-query";

import { AuditFilters } from "./filters";
import { AuditTable } from "./audit-table";

export const generateMetadata = () => pageTitle("nav.audit");

type Search = Partial<Record<keyof AuditFilterState, string>>;

/**
 * Spec 029: who did what, on which client, and when — as a timeline by
 * day, with filters chosen from lists and every sentence complete.
 */
export default async function AuditPage({ searchParams }: { searchParams: Promise<Search> }) {
  const principal = await requirePartnerPrincipal("/audit");
  if (!can(principal.role, "audit:read")) redirect("/");
  const { t, locale } = await getT(principal.locale);
  const sp = await searchParams;

  const state = readFilters(sp);
  const query = auditQuery(state, new Date());

  const api = backendFor(principal);
  // Spec 091 (6.2): filtrada por un cliente, es su auditoría y va en la zona y el
  // formato de su negocio. Si no se puede leer, la tabla dice que no sabe la zona.
  const [first, options, client] = await Promise.all([
    api.auditV2({ limit: 50, ...query, lang: locale }),
    api.auditFilters(locale),
    state.client ? api.getClient(state.client).catch(() => null) : Promise.resolve(undefined),
  ]);
  const business = client === undefined ? null : { timezone: client?.timezone ?? null, clock: client?.clock ?? null };
  const people = Object.fromEntries(options.people.map((p) => [p.value, p.label]));
  const categories = Object.fromEntries(options.categories.map((c) => [c.value, c.label]));
  const csv = new URLSearchParams({ ...query, lang: locale });
  const filtered = Object.keys(query).length > 0;

  return (
    <>
      <PageHeader
        size="display"
        title={t("audit.title")}
        description={t("audit.description")}
        actions={
          <Button nativeButton={false} variant="outline" render={<a href={`/api/audit/export?${csv.toString()}`} download />}>
            <Download aria-hidden="true" />
            {t("hu.audit.export")}
          </Button>
        }
      />
      <AuditFilters state={state} options={options} />
      {first.items.length === 0 ? (
        <EmptyState title={filtered ? t("hu.audit.empty.filtered") : t("audit.empty")} readonly />
      ) : (
        <AuditTable key={JSON.stringify(query)} first={first} query={query} people={people} categories={categories} me={principal.email} business={business} />
      )}
    </>
  );
}
