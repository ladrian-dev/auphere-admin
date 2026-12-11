import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import type { MessageOut } from "@/lib/backend";
import type { BusinessZone } from "@/lib/format";

import { MessageBubble } from "../message-bubble";

/** Spec 091: the business's zone the component now needs; not what these tests read. */
const ZONE: BusinessZone = { timeZone: "UTC", clock: "24h" };

const _BASE_INBOUND: MessageOut = {
  id: "msg_1",
  conversation_id: "conv_1",
  created_at: "2026-05-24T16:00:00Z",
  direction: "inbound",
  content: "Hola",
  intent: null,
  cost_usd: null,
  latency_ms: null,
  model: null,
  trace_id: null,
  tool_calls: [],
  status: "delivered",
  delivered_at: null,
  read_at: null,
  failed_at: null,
  failure_code: null,
  last_error: null,
  attempts: 0,
  provider_message_id: null,
  pricing_category: null,
  media_kind: null,
  media_mime: null,
  media_filename: null,
  media_size_bytes: null,
  media_transcript: null,
  reaction_emoji: null,
  reaction_target_wamid: null,
  context_message_id: null,
  interactive_payload: null,
  outcome_overall: null,
  outcome_retries: null,
  outcome_feedback: null,
  actor_kind: null,
  actor_id: null,
};

function outbound(overrides: Partial<MessageOut> = {}): MessageOut {
  return {
    ..._BASE_INBOUND,
    id: overrides.id ?? "msg_out_1",
    direction: "outbound",
    content: overrides.content ?? "Listo, te confirmo.",
    intent: "book",
    model: "anthropic/claude-sonnet-4-6",
    status: overrides.status ?? "sent",
    ...overrides,
  };
}

describe("MessageBubble — direction + header", () => {
  it("renders inbound message with cliente label", () => {
    render(<MessageBubble zone={ZONE} message={_BASE_INBOUND} />);
    expect(screen.getByText(/← Cliente/)).toBeInTheDocument();
    expect(screen.getByText("Hola")).toBeInTheDocument();
  });

  it("renders outbound message with intent and model in header", () => {
    render(<MessageBubble zone={ZONE} message={outbound()} />);
    expect(screen.getByText(/→ Agente/)).toBeInTheDocument();
    expect(screen.getByText(/book/)).toBeInTheDocument();
    expect(screen.getByText(/anthropic\/claude-sonnet-4-6/)).toBeInTheDocument();
  });

  it("shows status badge for outbound but not inbound", () => {
    const { rerender } = render(<MessageBubble zone={ZONE} message={_BASE_INBOUND} />);
    // Inbound: status is "delivered" but the badge should not render.
    expect(screen.queryByText("Entregado")).not.toBeInTheDocument();
    rerender(<MessageBubble zone={ZONE} message={outbound({ status: "delivered" })} />);
    expect(screen.getByText("Entregado")).toBeInTheDocument();
  });
});

describe("MessageBubble — interactive payload (B1)", () => {
  it("renders buttons interactive as chips", () => {
    const message = outbound({
      content: "Listo, ¿confirmas?",
      interactive_payload: {
        body: "¿Confirmas la reserva?",
        buttons: [
          { id: "yes", title: "Sí" },
          { id: "no", title: "No" },
        ],
      },
    });
    render(<MessageBubble zone={ZONE} message={message} />);
    expect(screen.getByTestId("interactive-preview")).toBeInTheDocument();
    const chips = screen.getAllByTestId("interactive-button");
    expect(chips.map((c) => c.textContent)).toEqual(["Sí", "No"]);
    expect(screen.getByText("¿Confirmas la reserva?")).toBeInTheDocument();
  });

  it("renders list interactive showing up to 6 items + 'more' line", () => {
    const message = outbound({
      content: "",
      interactive_payload: {
        body: "Elige una opción",
        list: {
          button: "Ver opciones",
          items: Array.from({ length: 8 }, (_, i) => ({
            id: `i${i}`,
            title: `Opción ${i + 1}`,
            description: i === 0 ? "primera" : undefined,
          })),
        },
      },
    });
    render(<MessageBubble zone={ZONE} message={message} />);
    const items = screen.getAllByTestId("interactive-list-item");
    expect(items).toHaveLength(6);
    expect(screen.getByText(/\+2 más/)).toBeInTheDocument();
    // First item shows description.
    expect(items[0].textContent).toContain("primera");
  });

  it("renders cta_url with button text + URL", () => {
    const message = outbound({
      content: "",
      interactive_payload: {
        body: "Pagás aquí:",
        cta_url: { text: "Pagar pedido", url: "https://shop.example/c/abc" },
      },
    });
    render(<MessageBubble zone={ZONE} message={message} />);
    expect(screen.getByTestId("interactive-cta-url")).toHaveTextContent(
      "Pagar pedido",
    );
    expect(screen.getByText("https://shop.example/c/abc")).toBeInTheDocument();
  });

  it("shows header and footer when set", () => {
    const message = outbound({
      content: "",
      interactive_payload: {
        body: "Cuerpo",
        header: "Reserva",
        footer: "Expira en 5 min",
        buttons: [{ id: "a", title: "OK" }],
      },
    });
    render(<MessageBubble zone={ZONE} message={message} />);
    expect(screen.getByText("Reserva")).toBeInTheDocument();
    expect(screen.getByText("Expira en 5 min")).toBeInTheDocument();
  });
});

describe("MessageBubble — outcome grader badge (B3)", () => {
  it("renders pass badge", () => {
    render(
      <MessageBubble zone={ZONE}
        message={outbound({ outcome_overall: "pass", outcome_retries: 0 })}
      />,
    );
    expect(screen.getByTestId("outcome-badge-pass")).toHaveTextContent("Pass");
  });

  it("renders fail badge with retry count", () => {
    render(
      <MessageBubble zone={ZONE}
        message={outbound({
          outcome_overall: "fail",
          outcome_retries: 2,
          outcome_feedback: "Falta tool_result que respalde la confirmación.",
        })}
      />,
    );
    const badge = screen.getByTestId("outcome-badge-fail");
    expect(badge).toHaveTextContent("Fail");
    expect(badge.textContent).toContain("r2");
  });

  it("skips badge when outcome_overall is null", () => {
    render(<MessageBubble zone={ZONE} message={outbound({ outcome_overall: null })} />);
    expect(screen.queryByTestId(/outcome-badge-/)).not.toBeInTheDocument();
  });
});

describe("MessageBubble — tool calls panel (B2)", () => {
  it("renders one entry per tool call with status color", () => {
    const message = outbound({
      tool_calls: [
        {
          tool: "woocommerce.list_products",
          status: "ok",
          result: { products: [{ id: 1, name: "Producto" }] },
        },
        {
          tool: "booking.create_appointment",
          status: "error",
          error: "connector_timeout",
          result: {},
        },
      ],
    });
    render(<MessageBubble zone={ZONE} message={message} />);
    const entries = screen.getAllByTestId("tool-call-entry");
    expect(entries).toHaveLength(2);
    expect(entries[0]).toHaveTextContent("woocommerce.list_products");
    expect(entries[1]).toHaveTextContent("connector_timeout");
  });

  it("does not render panel when there are no tool calls", () => {
    render(<MessageBubble zone={ZONE} message={outbound()} />);
    expect(screen.queryByTestId("tool-calls-panel")).not.toBeInTheDocument();
  });
});

describe("MessageBubble — media preview (B1)", () => {
  it("renders icon + filename + size for image", () => {
    const message = outbound({
      media_kind: "image",
      media_filename: "catalogo.jpg",
      media_mime: "image/jpeg",
      media_size_bytes: 524288,
      content: "[image]",
    });
    render(<MessageBubble zone={ZONE} message={message} />);
    expect(screen.getByTestId("media-preview-image")).toBeInTheDocument();
    expect(screen.getByText("catalogo.jpg")).toBeInTheDocument();
    expect(screen.getByText(/image\/jpeg/)).toBeInTheDocument();
    expect(screen.getByText(/512 kB/)).toBeInTheDocument();
  });

  it("renders transcript collapsible when present", () => {
    const message = outbound({
      media_kind: "audio",
      media_filename: "nota.ogg",
      media_mime: "audio/ogg",
      media_size_bytes: 18000,
      media_transcript: "Hola, quería preguntar por las máquinas",
    });
    render(<MessageBubble zone={ZONE} message={message} />);
    expect(screen.getByText("Transcripción")).toBeInTheDocument();
  });
});

describe("MessageBubble — footer telemetry (B5)", () => {
  it("renders latency and cost when present", () => {
    render(
      <MessageBubble zone={ZONE}
        message={outbound({ latency_ms: 423, cost_usd: 0.0042 })}
      />,
    );
    expect(screen.getByText(/423 ms/)).toBeInTheDocument();
    expect(screen.getByText(/\$0.0042/)).toBeInTheDocument();
  });

  it("renders failure_code when message failed", () => {
    render(
      <MessageBubble zone={ZONE}
        message={outbound({
          status: "failed",
          failure_code: "131047",
          last_error: "outside 24h window",
        })}
      />,
    );
    expect(screen.getByText(/err:131047/)).toBeInTheDocument();
  });

  it("does not render footer when there is no telemetry", () => {
    const { container } = render(<MessageBubble zone={ZONE} message={_BASE_INBOUND} />);
    // The footer has a border-t class; assert no such div exists.
    expect(container.querySelector(".border-t")).toBeNull();
  });
});

describe("MessageBubble — reactions and quoted replies", () => {
  it("renders reaction line", () => {
    render(
      <MessageBubble zone={ZONE}
        message={outbound({
          reaction_emoji: "👍",
          reaction_target_wamid: "wamid.HBgL_target_xyz_long",
          content: "[reaction]",
        })}
      />,
    );
    expect(screen.getByTestId("reaction-line")).toHaveTextContent("👍");
    // Component truncates wamid to 16 chars; assert the visible prefix.
    expect(screen.getByText(/wamid.HBgL_targe/)).toBeInTheDocument();
  });

  it("renders quoted reply chip", () => {
    render(
      <MessageBubble zone={ZONE}
        message={outbound({
          context_message_id: "wamid.HBgL_original_message_xyz_quoted",
        })}
      />,
    );
    expect(screen.getByText(/respondiendo a/)).toBeInTheDocument();
  });
});

/**
 * Spec 103 (T034; requisito 9.1; plan D1 y D2): the API gives each message its
 * `format` and a `readable` text without markers. The bubble shows both, never
 * writes a marker of its own, and keeps the raw `content` in a folded detail for
 * diagnosis. Without the two fields (an older API) it draws what it drew before.
 */
describe("MessageBubble — format and readable text (spec 103)", () => {
  /** Everything the bubble shows outside the folded raw content. */
  function shown(container: HTMLElement): string {
    const clone = container.cloneNode(true) as HTMLElement;
    clone.querySelectorAll("details[data-testid='raw-content']").forEach((d) => d.remove());
    return clone.textContent ?? "";
  }
  const MARKER = /\[[^\]]+\]/;

  it("shows the format and the readable text, and keeps the raw content folded", async () => {
    const { container } = render(
      <MessageBubble
        zone={ZONE}
        message={{
          ..._BASE_INBOUND,
          content: "[media:image]mira esto",
          format: "image",
          readable: "mira esto",
          media_kind: "image",
          media_mime: "image/jpeg",
          media_filename: null,
          media_size_bytes: 2048,
        }}
      />,
    );
    expect(screen.getByTestId("message-format")).toHaveTextContent("Foto");
    expect(screen.getByText("mira esto")).toBeInTheDocument();
    expect(shown(container)).not.toMatch(MARKER);
    const raw = screen.getByTestId("raw-content") as HTMLDetailsElement;
    expect(raw.tagName).toBe("DETAILS");
    expect(raw.open).toBe(false);
    expect(within(raw).getByText("Contenido en crudo")).toBeInTheDocument();
    expect(raw.textContent).toContain("[media:image]mira esto");
    expect(await axeViolations(container)).toEqual([]);
  });

  it.each([
    ["location", "[location:lat=40.4168,lon=-3.7038]Puerta del Sol", "Ubicación: Puerta del Sol", "Ubicación"],
    ["edit", "[unsupported:edit]", "El cliente editó un mensaje", "Edición"],
    ["unsupported", "[unsupported:poll]", "Una encuesta, que la plataforma no deja ver", "No soportado"],
    ["template", "[template:alert_escalation_v1] name='Ana'", "Plantilla alert_escalation_v1 con Ana", "Plantilla"],
    ["interactive_reply", "[interactive:button:yes]Sí", "Eligió «Sí»", "Botón elegido"],
  ])("a %s message reads in words, without the marker", (format, content, readable, label) => {
    const { container } = render(
      <MessageBubble zone={ZONE} message={{ ..._BASE_INBOUND, content, format, readable }} />,
    );
    expect(screen.getByTestId("message-format")).toHaveTextContent(label);
    expect(screen.getByText(readable)).toBeInTheDocument();
    expect(shown(container)).not.toMatch(MARKER);
    expect(screen.getByTestId("raw-content").textContent).toContain(content);
  });

  // CE-001 of the 103: one message of each format of the contract, each with its word and no brackets.
  it.each([
    "text", "image", "sticker", "audio", "video", "document", "location", "contacts", "interactive_reply",
    "order", "shared", "story", "edit", "delete", "unsupported", "template", "interactive", "reaction",
  ])("the %s format has a word of its own and shows no brackets", (format) => {
    const { container } = render(
      <MessageBubble zone={ZONE} message={{ ..._BASE_INBOUND, content: `[${format}:raw]`, format, readable: "Texto legible" }} />,
    );
    const label = screen.getByTestId("message-format").textContent ?? "";
    expect(label.replace("·", "").trim()).not.toBe(format);
    expect(shown(container)).not.toMatch(MARKER);
  });

  it("an empty readable text is a real value: a file sent without a caption shows no body", () => {
    const { container } = render(
      <MessageBubble
        zone={ZONE}
        message={outbound({
          content: "[image]",
          format: "image",
          readable: "",
          media_kind: "image",
          media_mime: "image/png",
          media_filename: null,
          media_size_bytes: 1024,
        })}
      />,
    );
    expect(shown(container)).not.toMatch(MARKER);
    // The media preview names the file by its format, not by a marker of its own.
    expect(within(screen.getByTestId("media-preview-image")).getByText("Foto")).toBeInTheDocument();
    expect(screen.getByTestId("raw-content").textContent).toContain("[image]");
  });

  it("a text message whose raw content is its readable text has nothing to fold", () => {
    render(<MessageBubble zone={ZONE} message={{ ..._BASE_INBOUND, content: "Hola", format: "text", readable: "Hola" }} />);
    expect(screen.getByTestId("message-format")).toHaveTextContent("Texto");
    expect(screen.getByText("Hola")).toBeInTheDocument();
    expect(screen.queryByTestId("raw-content")).not.toBeInTheDocument();
  });

  it("a format the panel does not know yet is shown as the API names it", () => {
    render(<MessageBubble zone={ZONE} message={{ ..._BASE_INBOUND, content: "x", format: "poll_vote", readable: "Votó en una encuesta" }} />);
    expect(screen.getByTestId("message-format")).toHaveTextContent("poll_vote");
  });

  it("without format and readable (an older API) it draws what it drew before", () => {
    render(<MessageBubble zone={ZONE} message={{ ..._BASE_INBOUND, content: "Hola de antes" }} />);
    expect(screen.getByText("Hola de antes")).toBeInTheDocument();
    expect(screen.queryByTestId("message-format")).not.toBeInTheDocument();
    expect(screen.queryByTestId("raw-content")).not.toBeInTheDocument();
  });

  it("a media preview without a file name never writes a marker of its own", () => {
    render(
      <MessageBubble
        zone={ZONE}
        message={outbound({ content: "", media_kind: "document", media_mime: "application/pdf", media_filename: null, media_size_bytes: 4096 })}
      />,
    );
    const preview = screen.getByTestId("media-preview-document");
    expect(preview.textContent).not.toMatch(MARKER);
    expect(within(preview).getByText("Documento")).toBeInTheDocument();
  });
});

/**
 * Gates del workspace sobre la burbuja (spec 103, T035). La burbuja es una
 * fila de la rejilla del historial (`grid gap-3`): sin `min-w-0`, su ancho
 * mínimo es el de la palabra más larga que lleve, la fila crece más que la
 * tarjeta y la tarjeta (`overflow-hidden`) corta el texto. Medido en Chromium a
 * 360 px: una URL de 120 caracteres en el texto legible ensanchaba la burbuja a
 * 619 px en una columna de 326. Un `tool call` abierto la llevaba a 702, y con
 * `min-w-0` solo en la burbuja su `<pre>` seguía saliéndose 378 px: la entrada
 * también es un elemento de rejilla y necesita el suyo.
 */
describe("MessageBubble — textos largos, foco y tema (gates de UI)", () => {
  const LONG_URL =
    "https://www.instagram.com/p/C1a2b3c4d5e6f7g8h9i0j1k2l3m4n5o6p7q8r9s0t1u2v3w4x5y6z7/?igsh=MTc4MmM1YmI2NzM0NWQ2Nw==";

  it("una URL larga en el texto legible se parte dentro de la burbuja, que no crece más que su columna", () => {
    render(
      <MessageBubble
        zone={ZONE}
        message={{ ..._BASE_INBOUND, content: `[shared]${LONG_URL}`, format: "shared", readable: `Mira ${LONG_URL}` }}
      />,
    );
    const body = screen.getByText(`Mira ${LONG_URL}`);
    expect(body.tagName).toBe("P");
    expect(body.className).toMatch(/\bwrap-anywhere\b/);
    expect(screen.getByTestId("message-bubble-msg_1").className).toMatch(/\bmin-w-0\b/);
  });

  it("un tool call abierto con una línea larga se desplaza dentro de su entrada, sin ensanchar la burbuja", () => {
    render(
      <MessageBubble
        zone={ZONE}
        message={outbound({ tool_calls: [{ tool: "book", status: "ok", result: { url: LONG_URL } }] })}
      />,
    );
    const entry = screen.getByTestId("tool-call-entry");
    expect(entry.className).toMatch(/\bmin-w-0\b/);
    expect(entry.querySelector("pre")?.className).toMatch(/\boverflow-x-auto\b/);
  });

  it("el contenido en crudo también se parte, sin barra horizontal", () => {
    render(
      <MessageBubble zone={ZONE} message={{ ..._BASE_INBOUND, content: `[shared]${LONG_URL}`, format: "shared", readable: "Publicación" }} />,
    );
    const pre = screen.getByTestId("raw-content").querySelector("pre");
    expect(pre?.className).toMatch(/\bwhitespace-pre-wrap\b/);
    expect(pre?.className).toMatch(/\bwrap-anywhere\b/);
  });

  // Es un `<summary>` nativo: el navegador lo abre con Intro y Espacio. jsdom
  // solo emula el clic (user-event no traduce esas teclas en un `summary`), así
  // que aquí se prueba que el teclado llega y que activarlo lo abre.
  it("«Contenido en crudo» se alcanza con el teclado, se abre, mide ≥24 px de alto, tiene anillo de 2 px y no anima", async () => {
    render(<MessageBubble zone={ZONE} message={{ ..._BASE_INBOUND, content: "[image]", format: "image", readable: "" }} />);
    const raw = screen.getByTestId("raw-content") as HTMLDetailsElement;
    const summary = within(raw).getByText("Contenido en crudo");
    expect(summary.tagName).toBe("SUMMARY");
    expect(summary.className).toMatch(/\bmin-h-6\b/);
    expect(summary.className).toMatch(/focus-visible:outline-2/);
    expect(summary.className).toMatch(/focus-visible:outline-ring/);
    expect(raw.outerHTML).not.toMatch(/\banimate-|\btransition/);
    await userEvent.tab();
    expect(document.activeElement).toBe(summary);
    await userEvent.click(summary);
    expect(raw.open).toBe(true);
  });

  it("oscuro: pasa axe con el tema oscuro y lo nuevo de la 103 solo usa tokens que cambian con él", async () => {
    const { container } = render(
      <div data-theme="dark">
        <MessageBubble
          zone={ZONE}
          message={{ ..._BASE_INBOUND, content: "[location:lat=40.4,lon=-3.7]Sol", format: "location", readable: "Ubicación: Sol" }}
        />
      </div>,
    );
    expect(await axeViolations(container)).toEqual([]);
    const pieces = [screen.getByTestId("message-format"), screen.getByTestId("raw-content")];
    const classes = pieces
      .flatMap((el) => [el, ...el.querySelectorAll("[class]")])
      .map((el) => el.getAttribute("class") ?? "")
      .join(" ");
    expect(classes).not.toMatch(/\[#|rgb\(|oklch\(|\b(?:bg|text|border)-(?:slate|gray|zinc|neutral|stone|white|black)\b|\bdark:/);
  });
});
