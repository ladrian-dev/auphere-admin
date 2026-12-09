import { NextResponse, type NextRequest } from "next/server";

import { OWNER_LINK_MAX_AGE, TOKEN_SHAPE, ownerLinkCookie } from "../../whatsapp/link-cookie";

const COOKIE = ownerLinkCookie("calendar");

/**
 * Spec 097 (8.1): where a professional's calendar link lands, like the owner's
 * links of specs 040 and 085. The token goes into the calendar's httpOnly
 * cookie and the browser is sent to `/connect/calendar`, so the address stops
 * showing it — also the one Google sends back to.
 */
export async function GET(request: NextRequest, { params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  const res = NextResponse.redirect(new URL("/connect/calendar", request.url), 303);
  res.headers.set("Referrer-Policy", "no-referrer");
  res.headers.set("Cache-Control", "no-store");
  if (TOKEN_SHAPE.test(token)) {
    res.cookies.set(COOKIE, token, {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/connect",
      maxAge: OWNER_LINK_MAX_AGE,
    });
  } else {
    res.cookies.delete({ name: COOKIE, path: "/connect" });
  }
  return res;
}
