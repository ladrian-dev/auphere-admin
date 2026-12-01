"use client";

/**
 * Spec 087 (research R2): every image goes through a canvas before it leaves
 * the browser. That caps it at 2560 px on its long side, drops its metadata
 * and makes it small enough for Vercel's 4.5 MB per request. The console and
 * the panel both sit behind that limit, so both use this one pass.
 *
 * WebP first. Not every browser encodes WebP from a canvas, and some return a
 * PNG without saying so, so the type that came back is checked. A PNG over
 * 3.5 MB is re-encoded as JPEG. Nothing leaves above 4 MB.
 */

export const ACCEPTED_TYPES = ["image/png", "image/jpeg", "image/webp"] as const;
export const MAX_SIDE = 2560;
export const MAX_BYTES = 4 * 1024 * 1024;
const PNG_CEILING = 3.5 * 1024 * 1024;

export type Normalized = { blob: Blob; type: string; width: number; height: number };

export class ImageTooLarge extends Error {}

/** The size to draw at, keeping the aspect ratio. Pure, so it is tested alone. */
export function fitWithin(width: number, height: number, max = MAX_SIDE): { width: number; height: number } {
  const long = Math.max(width, height);
  if (long <= max) return { width, height };
  const scale = max / long;
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
}

/** Which encoding to try next, given what the last attempt produced. Pure. */
export function nextEncoding(last: { type: string; size: number } | null): { type: string; quality?: number } | null {
  if (!last) return { type: "image/webp", quality: 0.9 };
  if (last.type === "image/webp" && last.size <= MAX_BYTES) return null;
  if (last.type === "image/png" && last.size <= PNG_CEILING) return null;
  if (last.type === "image/jpeg") return last.size <= MAX_BYTES ? null : { type: "image/jpeg", quality: 0.75 };
  return { type: "image/jpeg", quality: 0.9 };
}

function toBlob(canvas: HTMLCanvasElement, type: string, quality?: number): Promise<Blob | null> {
  return new Promise((resolve) => canvas.toBlob(resolve, type, quality));
}

async function draw(source: Blob | HTMLCanvasElement): Promise<HTMLCanvasElement> {
  if (source instanceof HTMLCanvasElement) {
    const size = fitWithin(source.width, source.height);
    if (size.width === source.width && size.height === source.height) return source;
    const scaled = document.createElement("canvas");
    scaled.width = size.width;
    scaled.height = size.height;
    scaled.getContext("2d")?.drawImage(source, 0, 0, size.width, size.height);
    return scaled;
  }
  const bitmap = await createImageBitmap(source);
  const size = fitWithin(bitmap.width, bitmap.height);
  const canvas = document.createElement("canvas");
  canvas.width = size.width;
  canvas.height = size.height;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("no canvas");
  ctx.drawImage(bitmap, 0, 0, size.width, size.height);
  bitmap.close();
  return canvas;
}

/** A pasted, chosen, captured or edited image, ready to upload. */
export async function normalizeImage(source: Blob | HTMLCanvasElement): Promise<Normalized> {
  const canvas = await draw(source);
  let last: { type: string; size: number } | null = null;
  let blob: Blob | null = null;
  for (let step = nextEncoding(null); step; step = nextEncoding(last)) {
    blob = await toBlob(canvas, step.type, step.quality);
    if (!blob) throw new Error("encode failed");
    last = { type: blob.type || step.type, size: blob.size };
  }
  if (!blob || blob.size > MAX_BYTES) throw new ImageTooLarge();
  return { blob, type: blob.type, width: canvas.width, height: canvas.height };
}
