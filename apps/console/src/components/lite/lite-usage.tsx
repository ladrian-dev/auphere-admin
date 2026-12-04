import { getT } from "@/i18n/server";
import { backendFor } from "@/lib/backend";
import type { ClientPrincipal } from "@/lib/principal";

import { LiteUsageView } from "./lite-usage-view";

type Search = { days?: string; agent?: string };

const PERIODS = new Set([7, 30, 90]);

/**
 * Spec 030 (US4): the Consumo of one client. Each read degrades on its own.
 * `?agent=` narrows the spend chart to one agent — only for a client with
 * more than one, and only to one of theirs (anything else is ignored).
 */
export async function LiteUsage({ principal, searchParams }: { principal: ClientPrincipal; searchParams: Search }) {
  const { t, locale } = await getT(principal.locale);
  const requested = Number(searchParams.days ?? 30);
  const days = PERIODS.has(requested) ? requested : 30;
  const api = backendFor(principal);
  // Spec 091: `me` also brings the business's zone, for «this month» of the balance.
  const me = await api.liteMe().catch(() => null);
  const agents = me && me.agents.length > 1 ? me.agents : [];
  const agent = agents.some((a) => a.id === searchParams.agent) ? searchParams.agent : undefined;
  const [summary, spend, detail, periodSpend] = await Promise.all([
    api.liteUsageSummary().catch(() => null),
    api.liteUsageSpend(days, agent).catch(() => null),
    api.liteUsageDetail(days).catch(() => null),
    // Spec 045: the technical detail's money is the client's whole spend, also
    // while the chart shows one agent — only then is it a second read.
    agent ? api.liteUsageSpend(days).catch(() => null) : Promise.resolve(undefined),
  ]);
  return (
    <LiteUsageView
      clientName={principal.clientName}
      summary={summary}
      spend={spend}
      detail={detail}
      periodSpend={periodSpend}
      days={days}
      agent={agent ?? ""}
      agents={agents}
      t={t}
      locale={locale}
      timeZone={me?.business.timezone ?? null}
    />
  );
}
