import { cookies } from "next/headers";

import { EmptyState } from "@nexus/ui";

import { getT } from "@/i18n/server";
import { consoleService, type ChannelSignupLinkInfo } from "@/lib/backend";

import { TOKEN_SHAPE, ownerLinkCookie } from "../whatsapp/link-cookie";
import { CalendarConnect, CalendarDone } from "./calendar-connect";

export const dynamic = "force-dynamic";

export async function generateMetadata() {
  const { t } = await getT();
  return { title: t("connect.calendar.meta"), robots: { index: false, follow: false } };
}

/** The links this page connects: a professional's calendar (097) and the all-bookings one (100). */
const CALENDAR_CHANNELS: ReadonlySet<ChannelSignupLinkInfo["channel"]> = new Set(["calendar", "calendar_center"]);

/**
 * Spec 097 (requisito 8): the page a professional opens from the link their
 * business or partner sent, to connect their own Google Calendar on their own
 * device, with no account. Google sends them back here with `?vuelta=1`.
 * This static route wins over `[kind]`, where `calendar` does not exist.
 *
 * Spec 100 (requisito 5): the same page, with the owner's words, for the link
 * of the all-bookings calendar («calendario del centro», `calendar_center`).
 */
export default async function CalendarLinkPage({ searchParams }: { searchParams: Promise<{ vuelta?: string | string[] }> }) {
  const { vuelta } = await searchParams;
  // The token came in the link and was moved to the calendar's cookie by
  // `[token]/route.ts`: this page's address never carries it (8.1).
  const token = (await cookies()).get(ownerLinkCookie("calendar"))?.value ?? "";
  const { t } = await getT();
  const dead = (state: ChannelSignupLinkInfo["state"]) => (
    <EmptyState title={t(`connect.dead.${state === "valid" ? "unknown" : state}`)} description={t("connect.dead.body")} readonly />
  );
  if (!TOKEN_SHAPE.test(token)) return dead("unknown");
  const info = await consoleService.channelSignupInfo(token).catch(() => null);
  if (!info) return <EmptyState title={t("connect.error.generic")} readonly />;
  const ours = CALENDAR_CHANNELS.has(info.channel ?? null);
  const target = info.channel === "calendar_center" ? "center" : "staff";
  // A link of another channel in this cookie is a link that does not exist here.
  if (info.state === "valid" && !ours) return dead("unknown");
  // Used, and the calendar it connected still is: «done», with the account (8.4).
  // Used otherwise, revoked or expired: which one, and to ask for another (8.5).
  if (info.state === "used" && ours && info.calendar?.status === "connected") {
    return <CalendarDone target={target} account={info.calendar.account} calendarName={info.calendar.calendar_name} />;
  }
  if (info.state !== "valid") return dead(info.state);
  const status = info.calendar?.status ?? "none";
  // Back from Google, or connected with no calendar chosen yet: look at the
  // account first, without going through Google again.
  const check = vuelta === "1" || status === "needs_calendar";
  return (
    <CalendarConnect
      target={target}
      staffName={info.staff_name ?? null}
      businessName={info.business_name}
      expiresAt={info.expires_at}
      // Connected by someone else while the link was alive: nothing to do here.
      initial={check ? "check" : status === "connected" ? "already" : "offer"}
    />
  );
}
