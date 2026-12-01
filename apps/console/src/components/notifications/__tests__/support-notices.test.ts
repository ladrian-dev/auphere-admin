import { describe, expect, it } from "vitest";

import { notificationText } from "../render";

/**
 * Spec 087 (10.1, 10.2): cada aviso de un ticket tiene su frase, en los dos
 * idiomas, y ninguno cae en «Aviso: support.ticket_opened» como pasaba con F4.
 */
const KINDS = [
  "support.reply",
  "support.waiting",
  "support.resolved",
  "support.closed",
  "support.idea_status",
  "support.reminder",
  "support.opened_by_auphere",
  "support.ticket_opened",
  "support.capability_requested",
];

describe("spec 087 — los avisos de tickets en la campana", () => {
  it.each(KINDS)("%s tiene frase en es y en", (kind) => {
    for (const locale of ["es", "en"] as const) {
      const text = notificationText(locale, {
        kind,
        data: { ticket_ref: "AU-134", title: "No lee las fotos", by_name: "Laura de Auphere", status: "planned" },
        external_client_ref: null,
      });
      expect(text).not.toMatch(/Aviso:|Notice:/);
      expect(text).toContain("AU-134");
      expect(text).not.toMatch(/\{[a-z_]+\}/);
    }
  });

  it("una respuesta dice quién y una idea dice su estado en palabras", () => {
    const reply = notificationText("es", { kind: "support.reply", data: { ticket_ref: "AU-1", title: "T", by_name: "Laura de Auphere" }, external_client_ref: null });
    expect(reply).toBe("Laura de Auphere ha respondido en AU-1 · T");
    const idea = notificationText("es", { kind: "support.idea_status", data: { ticket_ref: "AU-2", title: "Shopify", status: "shipped" }, external_client_ref: null });
    expect(idea).toBe("Tu idea AU-2 está ahora «Disponible» · Shopify");
  });
});
