"use server";

import { cookies } from "next/headers";
import { z } from "zod";

import { run, type ActionResult } from "@/lib/actions";
import { consoleService, type ChannelSignupCalendarNow } from "@/lib/backend";

import { TOKEN_SHAPE, ownerLinkCookie } from "../whatsapp/link-cookie";

/**
 * Spec 097 (8.2 to 8.4): what the professional's page asks the API. No
 * session: the token is the authorization and the API checks it (single use,
 * expiry, revocation, 10 calls a minute). It comes from the calendar's cookie,
 * never from the page. The console server forwards with its service credential.
 *
 * Like the owner's links (040, 085; see `OWNER_LINK_COOKIE`), the cookie is not
 * deleted once the link is used: deleting a cookie from an action re-renders
 * the page, which would then find no token and replace «done» with «this link
 * does not exist». The cookie lasts an hour; while it does, the page keeps
 * saying «done» with the account (`GET /{token}` still gives it for a used link).
 */
async function token(): Promise<string | null> {
  const value = (await cookies()).get(ownerLinkCookie("calendar"))?.value ?? "";
  return TOKEN_SHAPE.test(value) ? value : null;
}

const dead = { ok: false, status: 404, message: "link_unknown", code: "link_unknown" } as const;

/**
 * The provider's pass may have used the link before the page asked (the
 * professional came back from Google a little late): that 410 `link_used` is
 * «done», with the account the link still says.
 */
async function orDone(value: string, res: ActionResult<ChannelSignupCalendarNow>): Promise<ActionResult<ChannelSignupCalendarNow>> {
  if (res.ok || res.status !== 410 || res.code !== "link_used") return res;
  const info = await consoleService.channelSignupInfo(value).catch(() => null);
  // Spec 100: the all-bookings calendar's link (`calendar_center`) says it the same way.
  const calendar = info?.channel === "calendar" || info?.channel === "calendar_center" ? info.calendar : null;
  if (calendar?.status !== "connected") return res;
  return { ok: true, data: { status: "connected", account: calendar.account, calendar_name: calendar.calendar_name, calendars: null } };
}

/** «Conectar con Google»: where to send the browser. Only an http(s) address leaves the page. */
export async function calendarStartAction(): Promise<ActionResult<{ redirect_url: string }>> {
  const value = await token();
  if (!value) return dead;
  const res = await run(() => consoleService.channelSignupCalendarStart(value));
  if (!res.ok) return res;
  let protocol = "";
  try {
    protocol = new URL(res.data.redirect_url).protocol;
  } catch {
    // Not an address at all: same as one with the wrong protocol.
  }
  if (protocol !== "https:" && protocol !== "http:") {
    return { ok: false, status: 502, message: "redirect_url is not http(s)", code: "unexpected" };
  }
  return { ok: true, data: { redirect_url: res.data.redirect_url } };
}

/** Back from Google (or the account still has to choose): how the calendar stands now. */
export async function calendarRefreshAction(): Promise<ActionResult<ChannelSignupCalendarNow>> {
  const value = await token();
  if (!value) return dead;
  return orDone(value, await run(() => consoleService.channelSignupCalendarRefresh(value)));
}

const choice = z.object({ calendar_id: z.string().min(1).max(256) });

/** «Usar este»: one of that account's calendars. Never `null`: the page does not disconnect. */
export async function calendarChooseAction(raw: unknown): Promise<ActionResult<ChannelSignupCalendarNow>> {
  const value = await token();
  if (!value) return dead;
  const body = choice.safeParse(raw);
  if (!body.success) return { ok: false, status: 422, message: "calendar_id", code: "invalid" };
  const res = await run(async () => ({
    ...(await consoleService.channelSignupCalendarChoose(value, body.data.calendar_id)),
    calendars: null,
  }));
  return orDone(value, res);
}
