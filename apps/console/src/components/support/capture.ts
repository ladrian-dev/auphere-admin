"use client";

/**
 * Spec 087 (3.1–3.4, 3.9; research R1, R11): «Capturar esta pantalla».
 *
 * snapDOM paints what the partner sees (the viewport) without asking the
 * browser for permission, and is loaded with `import()` only when a capture is
 * asked for. Two rules on the copy it paints, never on the screen:
 *
 * - the dialog, its backdrop and the toasts are left out (`exclude`), so the
 *   image is the view behind;
 * - everything marked `data-private` (end customers' phones, names, messages)
 *   becomes a solid block of the same length, without a single original
 *   letter, before it is drawn. What is covered cannot be recovered from the
 *   image because it was never in it.
 *
 * No plan B (D8): if a page paints imperfectly, the partner pastes their own
 * screenshot. It only has to be legible in Chrome, Safari and Firefox.
 */

export class CaptureFailed extends Error {}

const EXCLUDE = [
  '[data-slot="dialog-content"]',
  '[data-slot="dialog-overlay"]',
  "[data-sonner-toaster]",
  "[data-capture-ignore]",
];

const BLOCK = "█";

function maskColor(): string {
  try {
    return getComputedStyle(document.documentElement).getPropertyValue("--foreground").trim() || "black";
  } catch {
    return "black";
  }
}

/** Cover every `data-private` node of a (cloned) tree with a solid block. */
export function maskPrivate(root: Element | null | undefined, color: string = maskColor()): void {
  if (!root) return;
  const marked = Array.from(root.querySelectorAll<HTMLElement>("[data-private]"));
  if (root instanceof HTMLElement && root.matches("[data-private]")) marked.unshift(root);
  for (const el of marked) {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      node.textContent = BLOCK.repeat((node.textContent ?? "").length);
    }
    for (const part of [el, ...Array.from(el.querySelectorAll<HTMLElement>("*"))]) {
      part.style.color = color;
      if (part instanceof HTMLImageElement || part.tagName === "svg" || part instanceof HTMLVideoElement || part instanceof HTMLCanvasElement) {
        part.style.visibility = "hidden";
      }
      if (part instanceof HTMLInputElement || part instanceof HTMLTextAreaElement) {
        part.value = BLOCK.repeat(part.value.length);
        part.setAttribute("value", part.value);
      }
    }
    el.style.backgroundColor = color;
    el.style.borderRadius = "2px";
  }
}

const MASK_PLUGIN = {
  name: "nexus-mask-private",
  afterClone(context: { clone?: Element | null }) {
    maskPrivate(context.clone ?? null);
  },
};

/** Whether this browser can paint the page into an image at all. */
export function canCapture(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof XMLSerializer !== "undefined" &&
    typeof HTMLCanvasElement !== "undefined" &&
    "toBlob" in HTMLCanvasElement.prototype
  );
}

/** The view behind the dialog, as a PNG, with what is private covered. */
export async function captureView(): Promise<Blob> {
  let snapdom: typeof import("@zumer/snapdom").snapdom;
  try {
    ({ snapdom } = await import("@zumer/snapdom"));
  } catch {
    throw new CaptureFailed("snapdom did not load");
  }
  try {
    const result = await snapdom(document.body, {
      clip: "viewport",
      exclude: EXCLUDE,
      excludeMode: "remove",
      plugins: [MASK_PLUGIN],
    });
    return await result.toBlob({ format: "png" });
  } catch (err) {
    throw new CaptureFailed(err instanceof Error ? err.message : "capture failed");
  }
}
