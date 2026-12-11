import { axeViolations } from "@nexus/ui/test/axe";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { LocaleProvider } from "@/i18n/client";
import { messages, type Locale } from "@/i18n/messages";
import type { InboxNoReplyReason, InboxThreadItem } from "@/lib/backend/inbox";

import { Thread } from "../thread";
import { ME, NOW, message } from "./fixtures";

/**
 * Spec 103, Fase 2 (T017–T019 y T022): la Bandeja pinta cada mensaje como lo
 * que es. Los ejemplos tienen la forma del contrato (`contracts/inbox-thread.md`)
 * y de `apps/api/tests/unit/test_103_message_view.py`: `text` es el texto
 * legible que da la API (para la app 1.3.1), así que una tarjeta no lo repite.
 */
const AGENT = { kind: "agent" as const, name: null, is_me: false };
const CONTACT = { kind: "contact" as const, name: null, is_me: false };
const MEDIA = "/api/lite/inbox/media/";

const file = (kind: string, o: Partial<NonNullable<InboxThreadItem["media"]>> = {}) => ({
  kind,
  filename: null,
  transcript: null,
  mime: null,
  size_bytes: null,
  stored: true,
  ...o,
});

/** Un mensaje de cada formato de la 102, más lo que envía el agente (2.1–2.4). */
function everyFormat(): InboxThreadItem[] {
  return [
    message({ id: "t-text", format: "text", text: "¿Abren el sábado?" }),
    message({ id: "t-image", format: "image", text: "así lo quiero", media: file("image", { filename: "foto.jpg", mime: "image/jpeg" }) }),
    message({ id: "t-sticker", format: "sticker", text: "", media: file("sticker", { mime: "image/webp" }) }),
    message({ id: "t-audio", format: "audio", text: "", media: file("audio", { mime: "audio/ogg", transcript: "Quería saber el precio" }) }),
    message({ id: "t-video", format: "video", text: "", media: file("video", { filename: "clip.mp4", mime: "video/mp4", size_bytes: 2_400_000 }) }),
    message({
      id: "t-doc",
      format: "document",
      text: "",
      media: file("document", { filename: "menu.pdf", mime: "application/pdf", size_bytes: 1_258_291 }),
    }),
    message({
      id: "t-loc",
      format: "location",
      text: "Ubicación: Casa",
      details: { name: "Casa", address: "Av. Principal 1", map_url: "https://www.google.com/maps/search/?api=1&query=10.492600,-66.852800" },
    }),
    message({
      id: "t-contacts",
      format: "contacts",
      text: "Contacto: Luis P · +34 600 111 222",
      details: { contacts: [{ name: "Luis P", phones: ["+34 600 111 222"] }] },
    }),
    message({ id: "t-reply", format: "interactive_reply", text: "Sí", details: { title: "Sí" } }),
    message({
      id: "t-order",
      format: "order",
      text: "Pedido: 2 × 2291\nNota del cliente: urgente",
      details: { items: [{ product_id: "2291", quantity: 2, price: "10.5", currency: "EUR" }], total: { amount: "21.0", currency: "EUR" } },
    }),
    message({
      id: "t-shared",
      format: "shared",
      text: "mira esto",
      details: { url: "https://www.instagram.com/p/ABC/", caption: "mira esto" },
    }),
    message({
      id: "t-story",
      format: "story",
      text: "Te mencionó en una historia",
      details: { url: "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=13", relation: "mention", caption: null },
      media: file("image", { mime: "image/jpeg" }),
    }),
    message({
      id: "t-unsupported",
      format: "unsupported",
      text: "Foto o vídeo de ver una vez (no se puede ver aquí)",
      details: { what: "Foto o vídeo de ver una vez" },
    }),
    message({
      id: "t-template",
      direction: "outbound",
      author: AGENT,
      delivery: "delivered",
      format: "template",
      text: "Plantilla «recordatorio»: Ana, mañana",
      details: { name: "recordatorio", values: [{ name: "nombre", value: "Ana" }, { name: "fecha", value: "mañana" }] },
    }),
    message({
      id: "t-interactive",
      direction: "outbound",
      author: AGENT,
      delivery: "read",
      format: "interactive",
      text: "¿Te viene bien el lunes?\nSí · No",
      details: { body: "¿Te viene bien el lunes?", header: null, footer: "Barbería Demo", options: ["Sí", "No"], cta: null },
    }),
  ];
}

function view(items: InboxThreadItem[], o: { locale?: Locale; loadCommentPost?: Parameters<typeof Thread>[0]["loadCommentPost"] } = {}) {
  return render(
    <LocaleProvider locale={o.locale ?? "es"}>
      <Thread items={items} hasOlder={false} loadingOlder={false} contactInitials="AT" now={NOW} onOlder={vi.fn()} loadCommentPost={o.loadCommentPost} />
    </LocaleProvider>,
  );
}

const thread = () => screen.getByRole("log");
const group = (name: string) => screen.getByRole("group", { name });

afterEach(() => {
  vi.restoreAllMocks();
});

describe("T017 · cada formato con su forma (1.1–1.5, 2.3, 4.1, 6.3, 6.4)", () => {
  it("un mensaje de cada formato, ninguno con corchetes", () => {
    view(everyFormat());
    expect(thread().textContent).not.toMatch(/[[\]]/);

    // Imagen con su pie: los dos (1.3).
    expect(screen.getByRole("img", { name: "foto.jpg" })).toHaveAttribute("src", `${MEDIA}t-image`);
    expect(screen.getByText("así lo quiero")).toBeInTheDocument();
    // Sticker: visible y con nombre, sin burbuja de texto.
    expect(screen.getByRole("img", { name: "Sticker" })).toHaveAttribute("src", `${MEDIA}t-sticker`);
    // Ubicación: nombre, dirección y «Abrir en el mapa»; su `text` no se repite.
    const loc = group("Ubicación");
    expect(within(loc).getByText("Casa")).toBeInTheDocument();
    expect(within(loc).getByText("Av. Principal 1")).toBeInTheDocument();
    expect(screen.queryByText("Ubicación: Casa")).toBeNull();
    // Contacto: nombre y teléfonos.
    const contacts = group("Contacto compartido");
    expect(within(contacts).getByText("Luis P")).toBeInTheDocument();
    expect(within(contacts).getByText("+34 600 111 222")).toBeInTheDocument();
    // Botón elegido.
    expect(screen.getByText("Eligió: Sí")).toBeInTheDocument();
    // Pedido: productos, cantidades y total.
    const order = group("Pedido");
    expect(within(order).getByText(/2 × 2291/)).toBeInTheDocument();
    expect(within(order).getByText(/Total: 21,00 €/)).toBeInTheDocument();
    // Publicación compartida, con su enlace y el texto del cliente.
    const shared = group("Publicación compartida");
    expect(within(shared).getByRole("link", { name: /Ver la publicación/ })).toHaveAttribute("href", "https://www.instagram.com/p/ABC/");
    expect(screen.getByText("mira esto")).toBeInTheDocument();
    // Historia: qué es, su enlace y su imagen guardada (6.2).
    const story = group("Historia");
    expect(within(story).getByText("Te mencionó en una historia")).toBeInTheDocument();
    expect(within(story).getByRole("link", { name: /Ver la historia/ })).toBeInTheDocument();
    expect(screen.getAllByRole("img", { name: "Imagen" }).some((img) => img.getAttribute("src") === `${MEDIA}t-story`)).toBe(true);
    // No soportado: el nombre de lo que es, en palabras.
    expect(within(group("Mensaje que no se puede ver aquí")).getByText("Foto o vídeo de ver una vez · No se puede ver aquí")).toBeInTheDocument();
    // Plantilla: su nombre y sus valores, sin la marca (2.2).
    const template = group("Plantilla");
    expect(within(template).getByText("Plantilla «recordatorio»")).toBeInTheDocument();
    expect(within(template).getByText("nombre: Ana")).toBeInTheDocument();
    expect(within(template).getByText("fecha: mañana")).toBeInTheDocument();
    // Botones del agente: el texto y las opciones (2.1).
    const interactive = group("Mensaje con opciones");
    expect(within(interactive).getByText("¿Te viene bien el lunes?")).toBeInTheDocument();
    const options = within(interactive).getByRole("list", { name: "Opciones" });
    expect(within(options).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Sí", "No"]);
    expect(within(interactive).getByText("Barbería Demo")).toBeInTheDocument();
    // Las opciones son lo que vio el cliente: aquí no se pulsan.
    expect(within(interactive).queryByRole("button")).toBeNull();
  });

  it("el audio con reproductor y el vídeo con <video controls>, desde la ruta de archivos", () => {
    const { container } = view(everyFormat());
    const audio = container.querySelector("audio");
    expect(audio).toHaveAttribute("src", `${MEDIA}t-audio`);
    expect(audio).toHaveAttribute("controls");
    // La duración la da el propio reproductor con los metadatos (D5: rangos).
    expect(audio).toHaveAttribute("preload", "metadata");
    expect(screen.getByText("Transcripción: Quería saber el precio")).toBeInTheDocument();
    const video = container.querySelector("video");
    expect(video).toHaveAttribute("src", `${MEDIA}t-video`);
    expect(video).toHaveAttribute("controls");
    expect(video).toHaveAttribute("preload", "metadata");
  });

  it("el documento dice su nombre, su tipo y su tamaño, y se abre", () => {
    view(everyFormat());
    const doc = group("Documento");
    expect(within(doc).getByText("menu.pdf")).toBeInTheDocument();
    expect(within(doc).getByText("PDF · 1,2 MB")).toBeInTheDocument();
    expect(within(doc).getByRole("link", { name: "Abrir menu.pdf" })).toHaveAttribute("href", `${MEDIA}t-doc`);
  });

  it("«Abrir en el mapa» es https, en otra pestaña y sin acceso a la Bandeja (6.4)", () => {
    view(everyFormat());
    const map = within(group("Ubicación")).getByRole("link", { name: /Abrir en el mapa/ });
    expect(map).toHaveAttribute("href", "https://www.google.com/maps/search/?api=1&query=10.492600,-66.852800");
    expect(map).toHaveAttribute("target", "_blank");
    expect(map).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("una ubicación sin coordenadas válidas no da «Abrir en el mapa», ni con un enlace que no se construyó con números", () => {
    view([
      message({ id: "a", format: "location", text: "Ubicación: Casa", details: { name: "Casa", address: null, map_url: null } }),
      message({
        id: "b",
        format: "location",
        text: "Ubicación: Otra",
        details: { name: "Otra", map_url: "https://www.google.com/maps/search/?api=1&query=Calle%20del%20cliente" },
      }),
      message({ id: "c", format: "location", text: "Ubicación: Lejos", details: { name: "Lejos", map_url: "https://www.google.com/maps/search/?api=1&query=95.0,10.0" } }),
      message({ id: "d", format: "location", text: "Ubicación: Fuera", details: { name: "Fuera", map_url: "https://evil.example/maps/search/?api=1&query=1,1" } }),
    ]);
    expect(screen.getAllByRole("group", { name: "Ubicación" })).toHaveLength(4);
    expect(screen.queryByRole("link", { name: /Abrir en el mapa/ })).toBeNull();
    expect(screen.getByText("Casa")).toBeInTheDocument();
  });

  it("un enlace que no es http(s) se enseña como texto, sin enlace (6.4)", () => {
    view([
      message({ id: "s", format: "shared", text: "Publicación compartida", details: { url: "javascript:alert(1)", caption: null } }),
      message({ id: "f", format: "story", text: "Respondió a tu historia", details: { url: "ftp://example.com/x", relation: "reply", caption: "¡qué lindo!" } }),
    ]);
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("javascript:alert(1)")).toBeInTheDocument();
    expect(screen.getByText("Respondió a tu historia")).toBeInTheDocument();
    expect(screen.getByText("¡qué lindo!")).toBeInTheDocument();
  });

  it("las reacciones van sobre su mensaje, y las filas `reaction` no tienen burbuja propia (1.5, 2.4)", () => {
    view([
      message({
        id: "target",
        format: "text",
        text: "Te espero a las 10",
        direction: "outbound",
        author: AGENT,
        delivery: "read",
        reactions: [{ emoji: "👍", author: CONTACT }],
      }),
      message({
        id: "mine",
        format: "text",
        text: "Perfecto",
        reactions: [
          { emoji: "❤️", author: AGENT },
          { emoji: "😂", author: ME },
        ],
      }),
      message({ id: "r1", format: "reaction", text: "Reaccionó 👍 a un mensaje" }),
      message({ id: "r2", format: "reaction", direction: "outbound", author: AGENT, text: "Reaccionó ❤️ a un mensaje", delivery: "read" }),
    ]);
    const [onAgent, onContact] = screen.getAllByRole("list", { name: "Reacciones" });
    expect(within(onAgent!).getByRole("listitem")).toHaveTextContent("👍");
    expect(within(onAgent!).getByRole("listitem")).toHaveTextContent("del cliente");
    expect(within(onContact!).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["❤️del agente", "😂tuya"]);
    expect(screen.queryByText(/Reaccionó/)).toBeNull();
  });

  it("un día con solo reacciones no deja una fecha suelta", () => {
    view([
      message({ id: "a", at: "2026-10-07T10:00:00Z", format: "text", text: "Hola", reactions: [{ emoji: "👍", author: AGENT }] }),
      message({ id: "r", at: "2026-10-08T09:00:00Z", format: "reaction", direction: "outbound", author: AGENT, text: "Reaccionó 👍 a un mensaje" }),
    ]);
    expect(screen.getByText("Ayer")).toBeInTheDocument();
    expect(screen.queryByText("Hoy")).toBeNull();
  });

  it("la cita: un trozo del citado, «Mensaje anterior» y «Mensaje eliminado» (1.4)", () => {
    view([
      message({ id: "q1", format: "text", text: "sí, esa", quote: { text: "¿Te viene bien el corte de las 10?", author: AGENT } }),
      message({ id: "q2", format: "text", text: "esa misma", quote: { missing: true } }),
      message({ id: "q3", format: "text", text: "y esa", quote: { deleted: true } }),
    ]);
    const quotes = thread().querySelectorAll("blockquote");
    expect(quotes).toHaveLength(3);
    expect(quotes[0]).toHaveTextContent("Responde a");
    expect(quotes[0]).toHaveTextContent("Agente");
    expect(quotes[0]).toHaveTextContent("¿Te viene bien el corte de las 10?");
    expect(quotes[1]).toHaveTextContent("Mensaje anterior");
    expect(quotes[2]).toHaveTextContent("Mensaje eliminado");
  });

  it("la cita con la forma real de la API (`QuoteOut` manda siempre los cuatro campos)", () => {
    view([
      message({ id: "q1", format: "text", text: "sí, esa", quote: { text: "¿A las 10?", author: AGENT, missing: false, deleted: false } }),
      message({ id: "q2", format: "text", text: "esa misma", quote: { text: null, author: null, missing: true, deleted: false } }),
      message({ id: "q3", format: "text", text: "y esa", quote: { text: null, author: null, missing: false, deleted: true } }),
    ]);
    const quotes = thread().querySelectorAll("blockquote");
    expect(quotes).toHaveLength(3);
    expect(quotes[0]).toHaveTextContent("¿A las 10?");
    expect(quotes[0]).not.toHaveTextContent("Mensaje anterior");
    expect(quotes[1]).toHaveTextContent("Mensaje anterior");
    expect(quotes[1]).not.toHaveTextContent("El cliente");
    expect(quotes[2]).toHaveTextContent("Mensaje eliminado");
  });

  it("la marca de editado, y «El cliente eliminó este mensaje» una sola vez", () => {
    view([
      message({ id: "e", format: "text", text: "a las 11 mejor", edited: true }),
      message({ id: "d", format: "text", text: "El cliente eliminó este mensaje", deleted: true, unsent: true }),
      message({ id: "w", format: "edit", text: "El cliente editó un mensaje", no_reply_reason: "edit" }),
      message({ id: "x", format: "delete", text: "El cliente eliminó un mensaje", no_reply_reason: "delete" }),
    ]);
    expect(screen.getByText(/editado/)).toBeInTheDocument();
    expect(screen.getAllByText("El cliente eliminó este mensaje")).toHaveLength(1);
    // Las filas del cambio (WhatsApp no dice cuál) son una línea discreta, sin burbuja.
    expect(screen.getByText(/^El cliente editó un mensaje/)).toBeInTheDocument();
    expect(screen.getByText(/^El cliente eliminó un mensaje/)).toBeInTheDocument();
  });

  it("un archivo del agente sin pie no enseña texto debajo (2.3)", () => {
    view([
      message({ id: "o", direction: "outbound", author: AGENT, delivery: "sent", format: "image", text: "", media: file("image", { filename: "carta.jpg" }) }),
    ]);
    const bubble = screen.getByRole("img", { name: "carta.jpg" }).closest("[data-slot='message-bubble']")!;
    expect(bubble).not.toBeNull();
    expect(bubble.querySelectorAll("p")).toHaveLength(0);
  });

  it.each<[InboxNoReplyReason, string]>([
    ["reaction", "El agente no respondió: era una reacción"],
    ["edit", "El agente no respondió: era una edición"],
    ["delete", "El agente no respondió: era un borrado"],
    ["closing", "El agente no respondió: el cliente cerró la conversación"],
    ["unreadable_repeat", "El agente no respondió: el cliente repitió algo que no se puede leer"],
    ["human_takeover", "El agente no respondió: una persona tomó el control"],
    ["paused", "El agente no respondió: la atención estaba en pausa"],
  ])("el motivo sin respuesta «%s» es una línea discreta, en palabras (4.1)", (reason, words) => {
    view([message({ id: "n", format: reason === "reaction" ? "reaction" : "text", text: "ok gracias", no_reply_reason: reason })]);
    expect(screen.getByText(words)).toBeInTheDocument();
    expect(thread().textContent).not.toContain(reason);
  });

  it("un motivo que la consola no conoce no se enseña, ni su código", () => {
    view([message({ id: "n", format: "text", text: "ok", no_reply_reason: "something_new" as InboxNoReplyReason })]);
    expect(screen.queryByText(/El agente no respondió/)).toBeNull();
    expect(thread().textContent).not.toContain("something_new");
  });

  describe("casos límite", () => {
    it("un pedido con más de tres productos da los tres primeros y «y N más»", () => {
      const items = [0, 1, 2, 3, 4].map((i) => ({ product_id: `P${i}`, quantity: 1, price: null, currency: null }));
      view([message({ id: "o", format: "order", text: "Pedido", details: { items } })]);
      const order = group("Pedido");
      expect(within(order).getAllByRole("listitem")).toHaveLength(3);
      expect(within(order).getByText("y 2 más")).toBeInTheDocument();
      expect(within(order).queryByText(/P3/)).toBeNull();
    });

    it("un producto sin cantidad (la API manda `quantity: null`) sale con su referencia, sin total", () => {
      const items = [
        { product_id: "2291", quantity: null, price: "10.5", currency: "EUR" },
        { product_id: "1180", quantity: 2, price: "4", currency: "EUR" },
      ];
      view([message({ id: "o", format: "order", text: "Pedido: 2291, 2 × 1180", details: { items } })]);
      const order = group("Pedido");
      expect(within(order).getAllByRole("listitem").map((li) => li.textContent?.replace(/\s/g, " "))).toEqual(["2291 · 10,50 €", "2 × 1180 · 4,00 €"]);
      expect(within(order).queryByText(/Total/)).toBeNull();
      expect(order.textContent).not.toMatch(/null|NaN/);
    });

    it("un contacto sin teléfono da solo el nombre", () => {
      view([message({ id: "c", format: "contacts", text: "Contacto: Eva", details: { contacts: [{ name: "Eva", phones: [] }] } })]);
      const card = group("Contacto compartido");
      expect(within(card).getByText("Eva")).toBeInTheDocument();
      expect(within(card).queryByRole("list")).toBeNull();
    });

    it("un texto de derecha a izquierda o con emojis compuestos se pinta entero, sin romper la burbuja", () => {
      const rtl = "مرحبا، هل أنتم مفتوحون يوم السبت؟";
      const emoji = "👩🏽‍💻👨‍👩‍👧‍👦🏳️‍🌈".repeat(12);
      view([message({ id: "r", format: "text", text: rtl }), message({ id: "e", format: "text", text: emoji })]);
      for (const text of [rtl, emoji]) {
        const p = screen.getByText(text);
        expect(p).toHaveAttribute("dir", "auto");
        expect(p.className).toMatch(/\[overflow-wrap:anywhere\]/);
        expect(p.className).toMatch(/whitespace-pre-wrap/);
      }
    });

    it("un `details` mal formado no rompe la burbuja: se lee el texto legible", () => {
      view([
        message({ id: "i", direction: "outbound", author: AGENT, format: "interactive", text: "hola", details: { body: 3, options: "x" } }),
        message({ id: "l", format: "location", text: "Ubicación", details: null }),
        message({ id: "o", format: "order", text: "Pedido: 1 × A", details: { items: "nope" } }),
      ]);
      expect(screen.getByText("hola")).toBeInTheDocument();
      expect(screen.getByText("Ubicación")).toBeInTheDocument();
      expect(screen.getByText("Pedido: 1 × A")).toBeInTheDocument();
    });

    it("una nota de voz de WhatsApp (`audio/ogg; codecs=opus`) se reproduce: el tipo se lee sin parámetros", () => {
      const { container } = view([
        message({ id: "v1", format: "audio", text: "", media: file("audio", { mime: "audio/ogg; codecs=opus" }) }),
        message({ id: "v2", format: "video", text: "", media: file("video", { mime: "Video/MP4; codecs=\"avc1.42E01E\"" }) }),
      ]);
      expect(container.querySelector("audio")).not.toBeNull();
      expect(container.querySelector("video")).not.toBeNull();
      expect(screen.queryByText("Este formato no se reproduce aquí")).toBeNull();
    });

    it("un formato de archivo sin archivo (historial importado, comprobante) enseña su texto y nada roto", () => {
      const { container } = view([
        message({ id: "h1", format: "image", text: "Foto", media: null }),
        message({ id: "h2", format: "document", text: "Comprobante de pago", media: null }),
      ]);
      expect(screen.getByText("Foto")).toBeInTheDocument();
      expect(screen.getByText("Comprobante de pago")).toBeInTheDocument();
      expect(container.querySelectorAll("[data-slot='message-bubble'] img, [data-slot='message-bubble'] a")).toHaveLength(0);
    });
  });

  it("ningún src de imagen, vídeo o audio sale de fuera de la ruta de archivos, salvo la imagen del post comentado (6.3)", async () => {
    const loadCommentPost = vi.fn(async () => ({
      ok: true as const,
      data: { text: "Nuevo horario", image_url: "https://scontent.cdninstagram.com/post.jpg", permalink: "https://www.instagram.com/p/X/" },
    }));
    const { container } = view(
      [...everyFormat(), message({ id: "cm", format: "text", text: "¿y el sábado?", comment: true })],
      { loadCommentPost },
    );
    await screen.findByText("Nuevo horario");
    const sources = Array.from(container.querySelectorAll("img, video, audio, source")).map((el) => el.getAttribute("src") ?? "");
    const outside = sources.filter((src) => !src.startsWith(MEDIA));
    expect(outside).toEqual(["https://scontent.cdninstagram.com/post.jpg"]);
  });

  it("una API sin `format` (antes de la 103) pinta como siempre", () => {
    view([message({ id: "old", text: "[media:image]", media: { kind: "image", filename: "x.jpg", transcript: null } })]);
    expect(screen.getByRole("img", { name: "x.jpg" })).toBeInTheDocument();
    expect(screen.getByText("[media:image]")).toBeInTheDocument();
  });
});

describe("T018 · los cinco estados de un archivo (6.1)", () => {
  it("cargando: un esqueleto de su tamaño final hasta que llega", () => {
    const { container } = view([
      message({ id: "img", format: "image", text: "", media: file("image", { filename: "a.jpg" }) }),
      message({ id: "vid", format: "video", text: "", media: file("video", { filename: "b.mp4", mime: "video/mp4" }) }),
    ]);
    const skeletons = () => container.querySelectorAll("[data-slot='skeleton']");
    expect(skeletons()).toHaveLength(2);
    for (const s of Array.from(skeletons())) expect(s.className).toMatch(/inset-0/);
    fireEvent.load(screen.getByRole("img", { name: "a.jpg" }));
    fireEvent.loadedMetadata(container.querySelector("video")!);
    expect(skeletons()).toHaveLength(0);
  });

  it("vacío: sin archivo guardado dice «No se pudo descargar el archivo», con su tipo, y no lo pide", () => {
    const { container } = view([
      message({ id: "v", format: "video", text: "", media: file("video", { filename: "b.mp4", stored: false }) }),
      message({ id: "i", format: "image", text: "mi foto", media: file("image", { stored: false }) }),
    ]);
    expect(container.querySelector("video, img")).toBeNull();
    const missing = screen.getAllByText("No se pudo descargar el archivo");
    expect(missing).toHaveLength(2);
    expect(screen.getByRole("group", { name: "Vídeo" })).toHaveTextContent("No se pudo descargar el archivo");
    expect(screen.getByRole("group", { name: "Imagen" })).toHaveTextContent("No se pudo descargar el archivo");
    expect(screen.getByText("mi foto")).toBeInTheDocument();
  });

  it.each<[Locale, string, string, string]>([
    ["es", "Archivo", "No se pudo descargar el archivo", "Documento"],
    ["en", "File", "The file couldn't be downloaded", "Document"],
  ])(
    "vacío en una historia (D8): la copia que no se guardó lo dice con un nombre neutro, sin reproductor y sin pedir el archivo (%s)",
    async (locale, neutral, missing, document) => {
      // La forma del contrato: `kind="document"` (lo que la 1.3.1 ya pinta) y
      // `stored=false`. No se sabe si era una foto o un vídeo, así que no se dice.
      const lost = file("document", { stored: false });
      const { container } = view(
        [
          message({
            id: "s1",
            format: "story",
            text: "Te mencionó en una historia",
            details: { url: "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=13", relation: "mention", caption: null },
            media: lost,
          }),
          message({
            id: "s2",
            format: "story",
            text: "¡qué lindo!",
            details: { url: "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=14", relation: "reply", caption: "¡qué lindo!" },
            media: lost,
          }),
        ],
        { locale },
      );
      expect(container.querySelector("img, video, audio, canvas")).toBeNull();
      expect(container.querySelector(`a[href^='${MEDIA}']`)).toBeNull();
      const notices = screen.getAllByRole("group", { name: neutral });
      expect(notices).toHaveLength(2);
      for (const n of notices) expect(n).toHaveTextContent(missing);
      expect(screen.queryByRole("group", { name: document })).toBeNull();
      // La tarjeta de la historia y lo que dijo el cliente siguen.
      expect(screen.getAllByRole("group", { name: locale === "es" ? "Historia" : "Story" })).toHaveLength(2);
      expect(screen.getByText("¡qué lindo!")).toBeInTheDocument();
      expect(await axeViolations()).toEqual([]);
    },
  );

  it("error: lo dice, ofrece reintentar y lo vuelve a pedir", () => {
    const { container } = view([message({ id: "v", format: "video", text: "", media: file("video", { filename: "b.mp4", mime: "video/mp4" }) })]);
    const first = container.querySelector("video")!;
    fireEvent.error(first);
    expect(screen.getByText("No se pudo cargar el archivo")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Descargar b.mp4" })).toHaveAttribute("href", `${MEDIA}v`);
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    const again = container.querySelector("video");
    expect(again).not.toBeNull();
    expect(again).not.toBe(first);
    expect(screen.queryByText("No se pudo cargar el archivo")).toBeNull();
  });

  it("error en una imagen: además del reintento, el enlace al archivo de siempre", () => {
    view([message({ id: "img", format: "image", text: null, media: file("image", { filename: "carta.jpg" }) })]);
    fireEvent.error(screen.getByRole("img", { name: "carta.jpg" }));
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByRole("link", { name: "Abrir carta.jpg" })).toHaveAttribute("href", `${MEDIA}img`);
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
  });

  it("parcial: un formato que el navegador no reproduce ofrece descargarlo, con su nombre", () => {
    const { container } = view([
      message({ id: "v", format: "video", text: "", media: file("video", { filename: "clip.3gp", mime: "video/3gpp" }) }),
      message({ id: "a", format: "audio", text: "", media: file("audio", { filename: "nota.amr", mime: "audio/amr" }) }),
    ]);
    expect(container.querySelector("video, audio")).toBeNull();
    expect(screen.getAllByText("Este formato no se reproduce aquí")).toHaveLength(2);
    const link = screen.getByRole("link", { name: "Descargar clip.3gp" });
    expect(link).toHaveAttribute("href", `${MEDIA}v`);
    expect(link).toHaveAttribute("download");
    expect(screen.getByRole("link", { name: "Descargar nota.amr" })).toBeInTheDocument();
  });

  it("ideal: el archivo, sin esqueleto ni avisos", () => {
    const { container } = view([message({ id: "v", format: "video", text: "", media: file("video", { mime: "video/mp4" }) })]);
    fireEvent.loadedMetadata(container.querySelector("video")!);
    expect(container.querySelector("[data-slot='skeleton']")).toBeNull();
    expect(screen.queryByText(/No se pudo|no se reproduce/)).toBeNull();
  });
});

describe("T019 · accesible (7.1–7.3)", () => {
  it.each<Locale>(["es", "en"])("axe sin fallos con todos los formatos (%s)", async (locale) => {
    view(everyFormat(), { locale });
    expect(await axeViolations()).toEqual([]);
  });

  it("cada formato tiene un nombre para el lector de pantalla, en los dos idiomas", () => {
    const names: Array<[string, string]> = [
      ["Ubicación", "Location"],
      ["Contacto compartido", "Shared contact"],
      ["Pedido", "Order"],
      ["Publicación compartida", "Shared post"],
      ["Historia", "Story"],
      ["Mensaje que no se puede ver aquí", "Message that can't be shown here"],
      ["Plantilla", "Template"],
      ["Mensaje con opciones", "Message with options"],
      ["Documento", "Document"],
      ["Opción elegida", "Chosen option"],
    ];
    const es = view(everyFormat());
    for (const [name] of names) expect(screen.getByRole("group", { name })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Sticker" })).toBeInTheDocument();
    es.unmount();
    view(everyFormat(), { locale: "en" });
    for (const [, name] of names) expect(screen.getByRole("group", { name })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Sticker" })).toBeInTheDocument();
    expect(screen.getByText("Chose: Sí")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open on the map/ })).toBeInTheDocument();
  });

  it("con `prefers-reduced-motion`, el sticker queda quieto: un fotograma, no la animación", () => {
    vi.spyOn(window, "matchMedia").mockImplementation(
      (query: string) =>
        ({
          matches: query.includes("prefers-reduced-motion"),
          media: query,
          onchange: null,
          addListener: () => {},
          removeListener: () => {},
          addEventListener: () => {},
          removeEventListener: () => {},
          dispatchEvent: () => false,
        }) as MediaQueryList,
    );
    const drawImage = vi.fn();
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({ drawImage } as unknown as CanvasRenderingContext2D);
    const created: HTMLImageElement[] = [];
    const RealImage = window.Image;
    vi.spyOn(window, "Image").mockImplementation(function () {
      const img = new RealImage();
      created.push(img);
      return img;
    } as unknown as () => HTMLImageElement);

    const { container } = view([message({ id: "s", format: "sticker", text: "", media: file("sticker", { mime: "image/webp" }) })]);
    expect(container.querySelector("img")).toBeNull();
    const still = screen.getByRole("img", { name: "Sticker" });
    expect(still.tagName).toBe("CANVAS");
    expect(created[0]?.src).toContain(`${MEDIA}s`);
    act(() => {
      created[0]!.dispatchEvent(new Event("load"));
    });
    expect(drawImage).toHaveBeenCalledTimes(1);
  });

  it("las áreas que se pulsan miden 24 × 24 o más", () => {
    view(everyFormat());
    // Una imagen que es enlace mide lo que la imagen (224 px): se mira el resto.
    const targets = Array.from(thread().querySelectorAll<HTMLElement>("[data-format] a, [data-format] button, a[data-format]")).filter(
      (el) => !el.querySelector("img, canvas"),
    );
    expect(targets.length).toBeGreaterThan(3);
    for (const el of targets) expect(el.className, el.textContent ?? "").toMatch(/\bmin-h-6\b|\bh-(?:8|9|10)\b|\bsize-(?:6|8|9)\b/);
  });
});

describe("T022 · textos (7.1)", () => {
  it("el borrado lo hizo «el cliente», en los dos idiomas", () => {
    expect(messages["inbox.message.unsent"]).toEqual({ es: "El cliente eliminó este mensaje", en: "The customer deleted this message" });
  });
});
