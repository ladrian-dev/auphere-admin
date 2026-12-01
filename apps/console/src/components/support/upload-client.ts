"use client";

import type { SupportUpload } from "@/lib/backend/support";
import { recordFailedRequest } from "@/lib/failed-requests";

export type UploadOutcome =
  | { ok: true; upload: SupportUpload }
  | { ok: false; reason: "type" | "too_large" | "failed" };

/**
 * Spec 087 (R2): one image to `app/api/support/uploads`, which forwards it to
 * the API. A failed upload notes its request id for the ticket's context.
 */
export async function uploadSupportImage(blob: Blob, filename: string): Promise<UploadOutcome> {
  const form = new FormData();
  form.set("file", blob, filename);
  let res: Response;
  try {
    res = await fetch("/api/support/uploads", { method: "POST", body: form });
  } catch {
    return { ok: false, reason: "failed" };
  }
  if (res.ok) return { ok: true, upload: (await res.json()) as SupportUpload };
  const requestId = res.headers?.get?.("x-request-id");
  if (requestId) recordFailedRequest(requestId);
  if (res.status === 413) return { ok: false, reason: "too_large" };
  if (res.status === 415) return { ok: false, reason: "type" };
  return { ok: false, reason: "failed" };
}
