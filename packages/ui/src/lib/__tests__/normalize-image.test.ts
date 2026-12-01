import { describe, expect, it } from "vitest";

import { MAX_BYTES, fitWithin, nextEncoding } from "../normalize-image";

/**
 * Spec 087 (R2): every image is capped at 2560 px and under 4 MB before it
 * travels. WebP first, and a browser that answers PNG to a WebP request is
 * caught by the type that came back.
 */
describe("spec 087 — normalizar una imagen", () => {
  it("cabe en 2560 px por su lado largo, sin deformarse", () => {
    expect(fitWithin(1440, 900)).toEqual({ width: 1440, height: 900 });
    expect(fitWithin(5120, 2880)).toEqual({ width: 2560, height: 1440 });
    expect(fitWithin(1000, 6000)).toEqual({ width: 427, height: 2560 });
  });

  it("WebP primero; si el navegador devuelve PNG grande, JPEG", () => {
    expect(nextEncoding(null)).toEqual({ type: "image/webp", quality: 0.9 });
    expect(nextEncoding({ type: "image/webp", size: 800_000 })).toBeNull();
    expect(nextEncoding({ type: "image/png", size: 900_000 })).toBeNull();
    expect(nextEncoding({ type: "image/png", size: 3_800_000 })).toEqual({ type: "image/jpeg", quality: 0.9 });
    expect(nextEncoding({ type: "image/webp", size: MAX_BYTES + 1 })).toEqual({ type: "image/jpeg", quality: 0.9 });
    expect(nextEncoding({ type: "image/jpeg", size: MAX_BYTES + 1 })).toEqual({ type: "image/jpeg", quality: 0.75 });
    expect(nextEncoding({ type: "image/jpeg", size: 1_000_000 })).toBeNull();
  });
});
