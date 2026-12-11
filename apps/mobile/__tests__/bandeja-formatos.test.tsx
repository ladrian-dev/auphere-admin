import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react-native";
import { Linking } from "react-native";

import type { ThreadItem } from "@/api/endpoints";
import { LOOK, MessageBubble } from "@/features/inbox/thread/bubble";
import { TRACK_INK } from "@/features/inbox/thread/formats/files";
import { docType, duration, httpUrl, mapUrl, playable, visibleItems } from "@/features/inbox/thread/formats/read";
import { t as translate, type Locale, type MessageKey } from "@/i18n/t";
import { bizClockOf } from "@/lib/biz-clock";
import { MIN_TARGET } from "@/theme/theme";
import { tokens } from "@/theme/tokens.gen";

/**
 * Spec 103, Fase 3 (T028): the app's Bandeja paints each format as what it is
 * (1.1–1.5, 2.1–2.4, 4.1), each file with its five states (6.1), every one
 * named for the screen reader in both languages (7.1). The player is
 * `expo-video`, simulated here: the native one is checked in the simulator (T030).
 */
const BIZ = bizClockOf(null);
const es = (k: MessageKey, v?: Record<string, string | number>) => translate("es", k, v);
const en = (k: MessageKey, v?: Record<string, string | number>) => translate("en", k, v);

jest.mock("@/features/inbox/thread/media", () => ({
  mediaUrl: (id: string) => `http://api/console/lite/inbox/messages/${id}/media`,
  mediaHeaders: jest.fn(async () => ({ Authorization: "Bearer tok", "X-App-Platform": "ios", "X-App-Version": "1.4.0" })),
}));
const mockImage = jest.fn();
jest.mock("expo-image", () => ({ Image: (p: unknown) => (mockImage(p), null) }));

type Listener = (payload: unknown) => void;
/** Just enough of `VideoPlayer`: its state, its methods, and its events, which a test fires. */
class MockPlayer {
  status = "loading";
  playing = false;
  duration = 0;
  currentTime = 0;
  timeUpdateEventInterval = 0;
  private listeners = new Map<string, Set<Listener>>();
  constructor(public source: unknown) {}
  addListener(name: string, fn: Listener) {
    const set = this.listeners.get(name) ?? new Set();
    set.add(fn);
    this.listeners.set(name, set);
    return { remove: () => set.delete(fn) };
  }
  emit(name: string, payload: unknown) {
    for (const fn of this.listeners.get(name) ?? []) fn(payload);
  }
  play = jest.fn(() => {
    this.playing = true;
    this.emit("playingChange", { isPlaying: true });
  });
  pause = jest.fn(() => {
    this.playing = false;
    this.emit("playingChange", { isPlaying: false });
  });
  seekBy = jest.fn();
  replay = jest.fn();
}
const mockPlayers: MockPlayer[] = [];
jest.mock("expo-video", () => {
  const React = jest.requireActual<typeof import("react")>("react");
  const RN = jest.requireActual<typeof import("react-native")>("react-native");
  return {
    useVideoPlayer: (source: unknown, setup?: (p: MockPlayer) => void) => {
      const ref = React.useRef<MockPlayer | null>(null);
      if (!ref.current) {
        ref.current = new MockPlayer(source);
        setup?.(ref.current);
        mockPlayers.push(ref.current);
      }
      return ref.current;
    },
    VideoView: (p: Record<string, unknown>) => <RN.View testID="video-view" {...p} />,
  };
});

const msg = (o: Partial<ThreadItem>): ThreadItem =>
  ({
    type: "message",
    id: "m1",
    at: "2026-12-11T10:15:00Z",
    direction: "inbound",
    author: { kind: "contact", name: "Ana", is_me: false },
    text: null,
    media: null,
    delivery: null,
    failure_reason: null,
    kind: null,
    detail: null,
    comment: false,
    unsent: false,
    opted_out: false,
    deleted: false,
    edited: false,
    reactions: [],
    ...o,
  }) as ThreadItem;
const file = (kind: string, o: Partial<NonNullable<ThreadItem["media"]>> = {}) => ({ kind, filename: null, transcript: null, mime: null, size_bytes: null, stored: true, ...o });
const agent = { kind: "agent" as const, name: "Ava", is_me: false };

const view = async (item: ThreadItem, o: { t?: typeof es; locale?: Locale; onOpen?: jest.Mock } = {}) =>
  render(<MessageBubble item={item} biz={BIZ} t={o.t ?? es} locale={o.locale ?? "es"} onOpen={o.onOpen ?? jest.fn()} />);

/** Nothing on screen or in what is spoken looks like an internal marker (1.2). */
function noMarkers() {
  const tree = JSON.stringify(screen.toJSON());
  expect(tree).not.toMatch(/\[(media|location|interactive|reaction|contacts|unsupported|template|image|video|audio|document|PEDIDO_WHATSAPP|mensaje|borrado)[:\]]/);
  expect(tree).not.toMatch(/undefined/);
}
const spoken = () => (screen.getByTestId("message-bubble").props as { accessibilityLabel: string }).accessibilityLabel;

beforeEach(() => {
  mockImage.mockClear();
  mockPlayers.length = 0;
});

describe("each format as what it is (1.1, 1.2)", () => {
  it("a text stays a text", async () => {
    await view(msg({ format: "text", text: "Hola" }));
    expect(screen.getByText("Hola")).toBeTruthy();
    noMarkers();
  });

  it("a photo is drawn with the phone's credential, and its caption under it (1.3)", async () => {
    await view(msg({ format: "image", text: "Mi recibo", media: file("image", { mime: "image/jpeg" }) }));
    await waitFor(() => expect(mockImage).toHaveBeenCalled());
    const props = mockImage.mock.calls.at(-1)![0] as { source: { uri: string; headers: Record<string, string> } };
    expect(props.source.uri).toContain("/messages/m1/media");
    expect(props.source.headers.Authorization).toBe("Bearer tok");
    expect(screen.getByText("Mi recibo")).toBeTruthy();
    expect(spoken()).toContain("Imagen");
    noMarkers();
  });

  it("a sticker is seen, has a name and never says «undefined»; with «Reducir movimiento» it stands still (7.1, 7.3)", async () => {
    await view(msg({ format: "sticker", media: file("sticker", { mime: "image/webp" }) }));
    await waitFor(() => expect(mockImage).toHaveBeenCalled());
    const props = mockImage.mock.calls.at(-1)![0] as { contentFit: string; autoplay?: boolean; accessibilityLabel?: string };
    expect(props.contentFit).toBe("contain");
    expect(props.autoplay).not.toBe(false);
    expect(spoken()).toMatch(/^El contacto\. Sticker\./);
    noMarkers();

    const appearance = require("@/theme/system-appearance") as { useSystemAppearance: () => unknown };
    const spy = jest.spyOn(appearance, "useSystemAppearance").mockReturnValue({ reduceTransparency: false, increaseContrast: false, reduceMotion: true });
    mockImage.mockClear();
    await view(msg({ id: "st2", format: "sticker", media: file("sticker", { mime: "image/webp" }) }));
    await waitFor(() => expect(mockImage).toHaveBeenCalled());
    expect((mockImage.mock.calls.at(-1)![0] as { autoplay?: boolean }).autoplay).toBe(false);
    spy.mockRestore();
  });

  it("a document says its name, its type and its size, and opens with its own type (not always PDF)", async () => {
    const onOpen = jest.fn();
    const mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
    await view(msg({ id: "doc1", format: "document", media: file("document", { filename: "presupuesto.docx", mime, size_bytes: 12_288 }) }), { onOpen });
    expect(screen.getByText("presupuesto.docx")).toBeTruthy();
    expect(screen.getByText("Word · 12 KB")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Abrir presupuesto.docx" }));
    expect(onOpen).toHaveBeenCalledWith("doc1", mime);
    noMarkers();
  });

  it("a place: its name, its address and «Abrir en el mapa», built from the coordinates only (6.4, D6)", async () => {
    const open = jest.spyOn(Linking, "openURL").mockResolvedValue(undefined);
    await view(
      msg({
        format: "location",
        text: "Ubicación: Clínica Brisa",
        details: { name: "Clínica Brisa", address: "Calle de los Almendros 8", map_url: "https://www.google.com/maps/search/?api=1&query=40.4168,-3.7038" },
      }),
    );
    expect(screen.getByText("Clínica Brisa")).toBeTruthy();
    expect(screen.getByText("Calle de los Almendros 8")).toBeTruthy();
    // The card says it once: the API's sentence does not go under it.
    expect(screen.queryByText("Ubicación: Clínica Brisa")).toBeNull();
    await fireEvent.press(screen.getByRole("link", { name: "Abrir en el mapa" }));
    expect(open).toHaveBeenCalledWith("https://www.google.com/maps/search/?api=1&query=40.416800,-3.703800");
    open.mockRestore();
    noMarkers();
  });

  it("a place without valid coordinates has no «Abrir en el mapa»", async () => {
    await view(msg({ format: "location", details: { name: "Casa", map_url: "https://www.google.com/maps/search/?api=1&query=200,10" } }));
    expect(screen.getByText("Casa")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Abrir en el mapa" })).toBeNull();
    expect(mapUrl({ lat: 91, lon: 0 })).toBeNull();
    expect(mapUrl({ map_url: "https://evil.test/?q=1,2" })).toBeNull();
  });

  it("a contact card: the name and the phones; without a phone, only the name", async () => {
    await view(msg({ format: "contacts", details: { contacts: [{ name: "Luis Pérez", phones: ["+34 600 111 222"] }, { name: "Sin teléfono", phones: [] }] } }));
    expect(screen.getByText("Luis Pérez")).toBeTruthy();
    expect(screen.getByText("+34 600 111 222")).toBeTruthy();
    expect(screen.getByText("Sin teléfono")).toBeTruthy();
    expect(spoken()).toContain("Contacto compartido");
    noMarkers();
  });

  it("the option the customer picked", async () => {
    await view(msg({ format: "interactive_reply", text: "Sí, confirmo", details: { title: "Sí, confirmo" } }));
    expect(screen.getByText("Eligió: Sí, confirmo")).toBeTruthy();
    noMarkers();
  });

  it("an order: the first three products, «y N más», the total and the note", async () => {
    const items = ["A1", "B2", "C3", "D4", "E5"].map((p) => ({ product_id: p, quantity: 2, price: "4.50", currency: "EUR" }));
    await view(msg({ format: "order", details: { items, total: { amount: "45.00", currency: "EUR" }, note: "Sin cebolla" } }));
    expect(screen.getByText(/^2 × A1/)).toBeTruthy();
    expect(screen.getByText(/^2 × C3/)).toBeTruthy();
    expect(screen.queryByText(/D4/)).toBeNull();
    expect(screen.getByText("y 2 más")).toBeTruthy();
    expect(screen.getByText(/^Total: 45,00/)).toBeTruthy();
    expect(screen.getByText("Nota del cliente: Sin cebolla")).toBeTruthy();
    noMarkers();
  });

  it("a shared post: its link, never a preview; and what is not http(s) is only text (6.3, 6.4)", async () => {
    const open = jest.spyOn(Linking, "openURL").mockResolvedValue(undefined);
    await view(msg({ format: "shared", details: { url: "https://www.instagram.com/p/abc/", caption: "Mira esto" } }));
    expect(screen.getByText("Publicación compartida")).toBeTruthy();
    expect(screen.getByText("Mira esto")).toBeTruthy();
    await fireEvent.press(screen.getByRole("link", { name: "Ver la publicación" }));
    expect(open).toHaveBeenCalledWith("https://www.instagram.com/p/abc/");
    expect(mockImage).not.toHaveBeenCalled();

    await view(msg({ id: "s2", format: "shared", details: { url: "javascript:alert(1)" } }));
    expect(screen.getByText("javascript:alert(1)")).toBeTruthy();
    expect(screen.queryByRole("link")).toBeNull();
    expect(httpUrl("javascript:alert(1)")).toBeNull();
    expect(httpUrl("https://a.test/x y")).toBeNull();
    open.mockRestore();
  });

  it("a mention in a story and a reply to one say which", async () => {
    await view(msg({ format: "story", details: { relation: "mention", url: "https://instagram.com/stories/x/1" } }));
    expect(screen.getByText("Te mencionó en una historia")).toBeTruthy();
    await view(msg({ id: "s2", format: "story", details: { relation: "reply" }, text: "¡Qué bonito!" }));
    expect(screen.getByText("Respondió a tu historia")).toBeTruthy();
    noMarkers();
  });

  it("the agent's template: its name and its values, in plain words (2.2)", async () => {
    await view(msg({ direction: "outbound", author: agent, delivery: "read", format: "template", details: { name: "recordatorio_cita", values: [{ name: "fecha", value: "jueves" }, { value: "16:30" }] } }));
    expect(screen.getByText("Plantilla «recordatorio_cita»")).toBeTruthy();
    expect(screen.getByText("fecha: jueves")).toBeTruthy();
    expect(screen.getByText("16:30")).toBeTruthy();
    noMarkers();
  });

  it("the agent's buttons: the text and the options it sent (2.1)", async () => {
    await view(
      msg({
        direction: "outbound",
        author: agent,
        format: "interactive",
        details: { header: "Citas", body: "¿Qué día te viene bien?", footer: "Clínica Brisa", options: ["Lunes", "Martes"], cta: { text: "Ver la web", url: "https://brisa.test" } },
      }),
    );
    for (const s of ["Citas", "¿Qué día te viene bien?", "Clínica Brisa", "Lunes", "Martes"]) expect(screen.getByText(s)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Ver la web" })).toBeTruthy();
    noMarkers();
  });

  it("what the platform does not let anyone see is named in words", async () => {
    await view(msg({ format: "unsupported", details: { what: "Una encuesta" } }));
    expect(screen.getByText("Una encuesta · No se puede ver aquí")).toBeTruthy();
    noMarkers();
  });

  it("an API before the 103 (no `format`): the file says what it is, as before", async () => {
    await view(msg({ id: "old", text: "Hola", media: { kind: "image", filename: null, transcript: null } as ThreadItem["media"] }));
    await waitFor(() => expect(mockImage).toHaveBeenCalled());
    expect(screen.getByText("Hola")).toBeTruthy();
  });

  it("a card whose details did not come falls back to the readable text", async () => {
    await view(msg({ format: "location", text: "Ubicación compartida", details: null }));
    expect(screen.getByText("Ubicación compartida")).toBeTruthy();
  });
});

describe("audio and video play inside the app, with the phone's credential (1.1, 8.1)", () => {
  it("a video plays in place: the player is only made on the first tap, with the headers and its own size while it loads", async () => {
    await view(msg({ id: "v1", format: "video", media: file("video", { mime: "video/mp4" }) }));
    expect(mockPlayers).toHaveLength(0);
    await fireEvent.press(screen.getByRole("button", { name: "Reproducir Vídeo" }));
    await waitFor(() => expect(mockPlayers).toHaveLength(1));
    const player = mockPlayers[0]!;
    // The route has no extension: the player is told it is a whole file, not a stream list.
    expect(player.source).toEqual({ uri: "http://api/console/lite/inbox/messages/v1/media", headers: expect.objectContaining({ Authorization: "Bearer tok" }), contentType: "progressive" });
    expect(screen.getByLabelText("Cargando Vídeo")).toBeTruthy();
    await act(async () => player.emit("statusChange", { status: "readyToPlay" }));
    expect(screen.queryByLabelText("Cargando Vídeo")).toBeNull();
    expect(screen.getByTestId("video-view").props.nativeControls).toBe(true);
    expect(player.play).toHaveBeenCalled();
  });

  it("a video that fails says so and «Reintentar» asks again, with the credential read again", async () => {
    const media = require("@/features/inbox/thread/media") as { mediaHeaders: jest.Mock };
    await view(msg({ id: "v2", format: "video", media: file("video", { mime: "video/mp4", filename: "clip.mp4" }) }));
    await fireEvent.press(screen.getByRole("button", { name: "Reproducir clip.mp4" }));
    await waitFor(() => expect(mockPlayers).toHaveLength(1));
    await act(async () => mockPlayers[0]!.emit("statusChange", { status: "error", error: { message: "boom" } }));
    expect(screen.getByText("No se pudo cargar el archivo")).toBeTruthy();
    expect(screen.queryByText(/boom/)).toBeNull();
    const before = media.mediaHeaders.mock.calls.length;
    await fireEvent.press(screen.getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(mockPlayers).toHaveLength(2));
    expect(media.mediaHeaders.mock.calls.length).toBeGreaterThan(before);
  });

  it("a voice note plays without a view, says its length, and its transcript stays under it", async () => {
    await view(msg({ id: "a1", format: "audio", media: file("audio", { mime: "audio/mp4", transcript: "Quería saber el precio" }) }));
    expect(screen.getByText("Transcripción: Quería saber el precio")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Reproducir Audio" }));
    await waitFor(() => expect(mockPlayers).toHaveLength(1));
    const player = mockPlayers[0]!;
    player.duration = 12.4;
    await act(async () => player.emit("statusChange", { status: "readyToPlay" }));
    await act(async () => player.emit("sourceLoad", { duration: 12.4 }));
    expect(screen.queryByTestId("video-view")).toBeNull();
    expect(player.play).toHaveBeenCalled();
    expect(screen.getByText("0:12")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Pausar Audio" }));
    expect(player.pause).toHaveBeenCalled();
  });
});

describe("the five states of a file (6.1)", () => {
  it("empty: no copy was kept, and nothing is asked for", async () => {
    await view(msg({ format: "video", media: file("video", { stored: false, mime: "video/mp4" }) }));
    expect(screen.getByText("No se pudo descargar el archivo")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Reproducir/ })).toBeNull();
    await view(msg({ id: "i2", format: "image", media: file("image", { stored: false }) }));
    expect(mockImage).not.toHaveBeenCalled();
  });

  it("loading: the image keeps its final size, busy, until it arrives", async () => {
    await view(msg({ id: "img", format: "image", media: file("image", { mime: "image/png" }) }));
    await waitFor(() => expect(mockImage).toHaveBeenCalled());
    expect(screen.getByLabelText("Cargando Imagen")).toBeTruthy();
    const props = mockImage.mock.calls.at(-1)![0] as { onLoad?: () => void };
    await act(async () => props.onLoad?.());
    expect(screen.queryByLabelText("Cargando Imagen")).toBeNull();
  });

  it("error: the image says so, offers «Reintentar» and still opens", async () => {
    const onOpen = jest.fn();
    await view(msg({ id: "img3", format: "image", media: file("image", { mime: "image/jpeg" }) }), { onOpen });
    await waitFor(() => expect(mockImage).toHaveBeenCalled());
    await act(async () => (mockImage.mock.calls.at(-1)![0] as { onError: () => void }).onError());
    expect(screen.getByText("No se pudo cargar el archivo")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Abrir Imagen" }));
    expect(onOpen).toHaveBeenCalledWith("img3", "image/jpeg");
    mockImage.mockClear();
    await fireEvent.press(screen.getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(mockImage).toHaveBeenCalled());
  });

  it("partial: a format this phone does not play is offered to open elsewhere, with its name", async () => {
    const onOpen = jest.fn();
    await view(msg({ id: "avi", format: "video", media: file("video", { mime: "video/x-msvideo", filename: "boda.avi" }) }), { onOpen });
    expect(screen.getByText("Este formato no se reproduce aquí")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Reproducir/ })).toBeNull();
    await fireEvent.press(screen.getByRole("button", { name: "Abrir boda.avi" }));
    expect(onOpen).toHaveBeenCalledWith("avi", "video/x-msvideo");
  });

  it("which types play is the phone's own list, not the browser's", () => {
    expect(playable("video", "video/mp4", "ios")).toBe(true);
    expect(playable("video", "video/webm", "ios")).toBe(false);
    expect(playable("audio", "audio/ogg; codecs=opus", "android")).toBe(true);
    expect(playable("audio", "audio/amr", "android")).toBe(true);
    expect(playable("audio", null, "ios")).toBe(true);
    // T030, iOS 26 simulator through the route's contract: a WhatsApp voice note (Ogg/Opus), M4A, ADTS AAC and MP3
    // play; a type the route serves as `application/octet-stream` (anything outside its INLINE_TYPES) does not.
    expect(playable("audio", "audio/ogg; codecs=opus", "ios")).toBe(true);
    for (const mime of ["audio/mp4", "audio/aac", "audio/mpeg"]) expect(playable("audio", mime, "ios")).toBe(true);
    for (const mime of ["audio/x-m4a", "audio/wav", "video/quicktime", "video/x-m4v"]) expect(playable(mime.startsWith("audio") ? "audio" : "video", mime, "ios")).toBe(false);
    // Not seen play on iOS: open elsewhere rather than a failed player.
    expect(playable("audio", "audio/amr", "ios")).toBe(false);
    expect(playable("video", "video/3gpp", "ios")).toBe(false);
    // Android only plays what the route serves with its own type, too.
    expect(playable("video", "video/webm", "android")).toBe(false);
    expect(docType("application/pdf", null)).toBe("PDF");
    expect(docType(null, "foto.HEIC")).toBe("HEIC");
    expect(duration(62)).toBe("1:02");
    expect(duration(null)).toBeNull();
  });
});

describe("what goes around a message (1.4, 1.5, 2.3, 2.4, 4.1)", () => {
  it("the message it answers: a piece of it; «Mensaje anterior» if not kept; «Mensaje eliminado» without its text", async () => {
    await view(msg({ text: "Sí, ese", quote: { text: "¿El jueves a las 16:30?", author: agent, missing: false, deleted: false } }));
    expect(screen.getByText("¿El jueves a las 16:30?")).toBeTruthy();
    expect(spoken()).toContain("Responde a");
    await view(msg({ id: "q2", text: "Vale", quote: { text: null, author: null, missing: true, deleted: false } }));
    expect(screen.getByText("Mensaje anterior")).toBeTruthy();
    await view(msg({ id: "q3", text: "Vale", quote: { text: "secreto", author: null, missing: false, deleted: true } }));
    expect(screen.getByText("Mensaje eliminado")).toBeTruthy();
    expect(screen.queryByText("secreto")).toBeNull();
  });

  it("the reactions sit on their message, and the screen reader hears whose", async () => {
    await view(msg({ direction: "outbound", author: agent, text: "Te esperamos", reactions: [{ emoji: "❤️", author: { kind: "contact", name: "Ana", is_me: false } }] }));
    expect(screen.getByText("❤️")).toBeTruthy();
    expect(spoken()).toContain("Reacciones: ❤️ del cliente");
  });

  it("an edited message says «editado»; a deleted one says so once, without its text or its quote", async () => {
    await view(msg({ text: "Mañana a las 5", edited: true }));
    expect(screen.getByText(/editado/)).toBeTruthy();
    await view(msg({ id: "d1", text: null, deleted: true, quote: { text: "algo", author: null, missing: false, deleted: false } }));
    expect(screen.getAllByText("El cliente eliminó este mensaje")).toHaveLength(1);
    expect(screen.queryByText("algo")).toBeNull();
    // Instagram and Messenger said it with `unsent`, as the 1.3.1 already did.
    await view(msg({ id: "d2", text: null, unsent: true }));
    expect(screen.getAllByText("El cliente eliminó este mensaje")).toHaveLength(1);
  });

  it("a file the agent sent without a caption shows nothing under it (2.3)", async () => {
    await view(msg({ direction: "outbound", author: agent, format: "document", text: null, media: file("document", { filename: "menu.pdf", mime: "application/pdf" }) }));
    expect(screen.getByText("menu.pdf")).toBeTruthy();
    expect(JSON.stringify(screen.toJSON())).not.toMatch(/\[document\]|\[image\]/);
  });

  it.each([
    ["reaction", "El agente no respondió: era una reacción"],
    ["edit", "El agente no respondió: era una edición"],
    ["delete", "El agente no respondió: era un borrado"],
    ["closing", "El agente no respondió: el cliente cerró la conversación"],
    ["unreadable_repeat", "El agente no respondió: el cliente repitió algo que no se puede leer"],
    ["human_takeover", "El agente no respondió: una persona tomó el control"],
    ["paused", "El agente no respondió: la atención estaba en pausa"],
  ])("why the agent did not answer (%s), in a quiet line", async (reason, words) => {
    await view(msg({ text: "Gracias", no_reply_reason: reason as ThreadItem["no_reply_reason"] }));
    expect(screen.getByText(words)).toBeTruthy();
  });

  it("a reason this version does not know says nothing, never the code", async () => {
    await view(msg({ text: "Gracias", no_reply_reason: "something_new" as ThreadItem["no_reply_reason"] }));
    expect(screen.queryByText(/something_new|El agente no respondió/)).toBeNull();
  });

  it("the rows of a change are not bubbles: a reaction only says why, an edit and a deletion are a line", async () => {
    await view(msg({ id: "r1", format: "reaction", text: "Reaccionó ❤️ a un mensaje", no_reply_reason: "reaction" }));
    expect(screen.queryByTestId("message-bubble")).toBeNull();
    expect(screen.queryByText("Reaccionó ❤️ a un mensaje")).toBeNull();
    expect(screen.getByText("El agente no respondió: era una reacción")).toBeTruthy();
    await view(msg({ id: "e1", format: "edit", text: "El cliente editó un mensaje" }));
    expect(screen.queryByTestId("message-bubble")).toBeNull();
    expect(screen.getByText(/^El cliente editó un mensaje · /)).toBeTruthy();
    await view(msg({ id: "x1", format: "delete" }));
    expect(screen.getByText(/^El cliente eliminó un mensaje · /)).toBeTruthy();
  });

  it("the thread drops a reaction row that has nothing to say, and keeps the rest", () => {
    const items = [
      msg({ id: "a", text: "Hola" }),
      msg({ id: "b", format: "reaction", text: "Reaccionó" }),
      msg({ id: "c", format: "reaction", text: "Reaccionó", no_reply_reason: "reaction" }),
      msg({ id: "d", format: "edit" }),
      msg({ id: "e", type: "event", kind: "takeover" }),
    ];
    expect(visibleItems(items).map((i) => i.id)).toEqual(["a", "c", "d", "e"]);
  });

  it("a long word, a run of composed emojis and a right-to-left text are drawn whole", async () => {
    const long = "Donaudampfschifffahrtsgesellschaftskapitänsmütze 👩‍👩‍👧‍👦👨🏽‍💻🏳️‍🌈 مرحبا بكم في العيادة";
    await view(msg({ text: long }));
    expect(screen.getByText(long)).toBeTruthy();
  });
});

describe("named for the screen reader in both languages (7.1)", () => {
  it.each([
    ["es", es, "Sticker", "Ubicación", "Abrir en el mapa", "Reproducir Vídeo"],
    ["en", en, "Sticker", "Location", "Open on the map", "Play Video"],
  ] as const)("%s", async (locale, t, sticker, location, map, play) => {
    await view(msg({ format: "sticker", media: file("sticker") }), { t, locale });
    expect(spoken()).toContain(sticker);
    await view(msg({ id: "l", format: "location", details: { name: "X", map_url: "https://www.google.com/maps/search/?api=1&query=1,2" } }), { t, locale });
    expect(spoken()).toContain(location);
    expect(screen.getByRole("link", { name: map })).toBeTruthy();
    await view(msg({ id: "v", format: "video", media: file("video", { mime: "video/mp4" }) }), { t, locale });
    expect(screen.getByRole("button", { name: play })).toBeTruthy();
  });

  it("the bubble is one element for VoiceOver and TalkBack, and its controls are its actions (7.2)", async () => {
    const open = jest.spyOn(Linking, "openURL").mockResolvedValue(undefined);
    await view(msg({ format: "location", details: { name: "X", map_url: "https://www.google.com/maps/search/?api=1&query=1,2" } }));
    const bubble = screen.getByTestId("message-bubble");
    expect(bubble.props.accessibilityActions).toEqual([{ name: "map", label: "Abrir en el mapa" }]);
    await act(async () => bubble.props.onAccessibilityAction({ nativeEvent: { actionName: "map" } }));
    expect(open).toHaveBeenCalledWith("https://www.google.com/maps/search/?api=1&query=1.000000,2.000000");
    open.mockRestore();

    await view(msg({ id: "v", format: "video", media: file("video", { mime: "video/mp4" }) }), { t: en, locale: "en" });
    const video = screen.getByTestId("message-bubble");
    expect(video.props.accessibilityActions).toEqual([{ name: "play", label: "Play Video" }]);
    await act(async () => video.props.onAccessibilityAction({ nativeEvent: { actionName: "play" } }));
    await waitFor(() => expect(mockPlayers).toHaveLength(1));
  });

  it("every control is at least 44 points tall (7.2)", async () => {
    await view(msg({ id: "v", format: "video", media: file("video", { mime: "video/mp4" }) }));
    const style = (el: { props: { style?: unknown } }) => Object.assign({}, ...[el.props.style].flat(3).filter(Boolean)) as { minHeight?: number; height?: number };
    const play = screen.getByRole("button", { name: "Reproducir Vídeo" });
    expect(Math.max(style(play).minHeight ?? 0, style(play).height ?? 0)).toBeGreaterThanOrEqual(44);
    await view(msg({ id: "l", format: "location", details: { name: "X", map_url: "https://www.google.com/maps/search/?api=1&query=1,2" } }));
    const link = screen.getByRole("link", { name: "Abrir en el mapa" });
    expect(style(link).minHeight ?? 0).toBeGreaterThanOrEqual(44);
  });
});

describe("a file whose download failed, of a kind this version does not know (6.1)", () => {
  beforeEach(() => {
    mockImage.mockClear();
    mockPlayers.length = 0;
  });

  it("a story whose picture could not be kept says so inside its card — never empty, never a player", async () => {
    await view(
      msg({
        format: "story",
        details: { relation: "mention", url: "https://instagram.com/stories/x/1" },
        media: file("story", { stored: false }),
      }),
    );
    const card = screen.getByTestId("format-story");
    expect(within(card).getByText("Te mencionó en una historia")).toBeTruthy();
    expect(within(card).getByText("No se pudo descargar el archivo")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Reproducir/ })).toBeNull();
    expect(screen.queryByTestId("video-view")).toBeNull();
    expect(mockImage).not.toHaveBeenCalled();
    expect(mockPlayers).toHaveLength(0);
    expect(spoken()).toContain("No se pudo descargar el archivo");
    noMarkers();
  });

  it("the API's story without a copy (kind «document», nothing else) is «Archivo», never «Documento», and does not open", async () => {
    const onOpen = jest.fn();
    await view(
      msg({
        format: "story",
        details: { relation: "reply", caption: "¡Qué bonito!" },
        text: "Respondió a tu historia: ¡Qué bonito!",
        media: file("document", { stored: false, mime: null, size_bytes: null, filename: null }),
      }),
      { onOpen },
    );
    const card = screen.getByTestId("format-story");
    expect(within(card).getByText("Respondió a tu historia")).toBeTruthy();
    const notice = within(card).getByTestId("file-notice");
    expect(within(notice).getByText("Archivo")).toBeTruthy();
    expect(within(notice).getByText("No se pudo descargar el archivo")).toBeTruthy();
    expect(screen.getByText("¡Qué bonito!")).toBeTruthy();
    expect(screen.queryByText("Documento")).toBeNull();
    expect(screen.queryByRole("button", { name: /^(Abrir|Reproducir)/ })).toBeNull();
    expect(mockPlayers).toHaveLength(0);
    expect(spoken()).toMatch(/Respondió a tu historia\. Archivo\. No se pudo descargar el archivo/);
    expect(spoken()).not.toMatch(/Documento/);
    expect(onOpen).not.toHaveBeenCalled();
  });

  it("any message: a file of an unknown kind that was not kept is the same notice, named as a file", async () => {
    await view(msg({ format: "text", text: "Mira esto", media: file("ephemeral_view", { stored: false }) }));
    const notice = screen.getByTestId("file-notice");
    expect(within(notice).getByText("Archivo")).toBeTruthy();
    expect(within(notice).getByText("No se pudo descargar el archivo")).toBeTruthy();
    expect(screen.getByText("Mira esto")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Abrir/ })).toBeNull();
    expect(spoken()).toMatch(/Archivo\. No se pudo descargar el archivo/);
    expect(spoken()).not.toMatch(/Documento/);
  });
});

it("6.1: a file not kept with no kind at all still says so (never an empty bubble)", async () => {
  await view(msg({ format: "story", details: null, text: "Te mencionó en una historia", media: file("", { stored: false }) }));
  expect(screen.getByText("No se pudo descargar el archivo")).toBeTruthy();
  expect(screen.getByText("Te mencionó en una historia")).toBeTruthy();
});

// ── T037: the UI gates on the phone (6.1, 7.1–7.3) ──────────────────────
// Each case was red before its fix (2026-12-11).

describe("T037: a file never stays loading, and a retry never reuses the old credential (6.1)", () => {
  const media = () => require("@/features/inbox/thread/media") as { mediaHeaders: jest.Mock };

  it.each([
    ["image", "Imagen"],
    ["sticker", "Sticker"],
  ])("%s: no credential (null, or offline while renewing) is the error state with «Reintentar», not an endless skeleton", async (kind, name) => {
    media().mediaHeaders.mockImplementationOnce(async () => null);
    await view(msg({ id: `nocred-${kind}`, format: kind as ThreadItem["format"], media: file(kind, { mime: "image/webp" }) }));
    expect(await screen.findByText("No se pudo cargar el archivo")).toBeTruthy();
    expect(screen.queryByLabelText(`Cargando ${name}`)).toBeNull();
    expect(mockImage).not.toHaveBeenCalled();
    // Offline while renewing: `refresh()` throws.
    media().mediaHeaders.mockImplementationOnce(async () => {
      throw new Error("offline");
    });
    await fireEvent.press(screen.getByRole("button", { name: "Reintentar" }));
    expect(await screen.findByText("No se pudo cargar el archivo")).toBeTruthy();
    expect(mockImage).not.toHaveBeenCalled();
    // Back online: «Reintentar» draws it.
    await fireEvent.press(screen.getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(mockImage).toHaveBeenCalled());
    expect(screen.queryByText("No se pudo cargar el archivo")).toBeNull();
  });

  it("«Reintentar» asks with the new credential only — nothing goes out with the old one while it is read", async () => {
    media().mediaHeaders.mockImplementationOnce(async () => ({ Authorization: "Bearer old" }));
    await view(msg({ id: "stale", format: "image", media: file("image", { mime: "image/jpeg" }) }));
    await waitFor(() => expect(mockImage).toHaveBeenCalled());
    await act(async () => (mockImage.mock.calls.at(-1)![0] as { onError: () => void }).onError());
    mockImage.mockClear();
    let release: (h: Record<string, string>) => void = () => undefined;
    media().mediaHeaders.mockImplementationOnce(() => new Promise((r) => (release = r)));
    await fireEvent.press(screen.getByRole("button", { name: "Reintentar" }));
    expect(mockImage).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Cargando Imagen")).toBeTruthy();
    await act(async () => release({ Authorization: "Bearer new" }));
    await waitFor(() => expect(mockImage).toHaveBeenCalled());
    for (const [p] of mockImage.mock.calls) expect((p as { source: { headers: Record<string, string> } }).source.headers.Authorization).toBe("Bearer new");
  });

  it("a video keeps its picture and its controls when it buffers again or skips: the cover is only for the first load", async () => {
    await view(msg({ id: "v3", format: "video", media: file("video", { mime: "video/mp4" }) }));
    await fireEvent.press(screen.getByRole("button", { name: "Reproducir Vídeo" }));
    await waitFor(() => expect(mockPlayers).toHaveLength(1));
    const player = mockPlayers[0]!;
    expect(screen.getByLabelText("Cargando Vídeo")).toBeTruthy();
    await act(async () => player.emit("statusChange", { status: "readyToPlay" }));
    // expo-video goes back to «loading» on every rebuffer and every seek (iOS and Android).
    await act(async () => player.emit("statusChange", { status: "loading" }));
    expect(screen.queryByLabelText("Cargando Vídeo")).toBeNull();
    expect(screen.getByTestId("video-view")).toBeTruthy();
  });
});

/** Every state of every control the formats draw, as the phone reaches it. */
const STATES: [string, () => Promise<unknown>][] = [
  ["image, loading", () => view(msg({ id: "s1", format: "image", media: file("image", { mime: "image/jpeg" }) }))],
  [
    "image, error",
    async () => {
      await view(msg({ id: "s2", format: "image", media: file("image", { mime: "image/jpeg" }) }));
      await waitFor(() => expect(mockImage).toHaveBeenCalled());
      await act(async () => (mockImage.mock.calls.at(-1)![0] as { onError: () => void }).onError());
    },
  ],
  [
    "sticker, error",
    async () => {
      await view(msg({ id: "s3", format: "sticker", media: file("sticker", { mime: "image/webp" }) }));
      await waitFor(() => expect(mockImage).toHaveBeenCalled());
      await act(async () => (mockImage.mock.calls.at(-1)![0] as { onError: () => void }).onError());
    },
  ],
  ["audio, before playing", () => view(msg({ id: "s4", format: "audio", media: file("audio", { mime: "audio/ogg" }) }))],
  [
    "audio, playing",
    async () => {
      await view(msg({ id: "s5", format: "audio", media: file("audio", { mime: "audio/ogg" }) }));
      await fireEvent.press(screen.getByRole("button", { name: "Reproducir Audio" }));
      await waitFor(() => expect(mockPlayers).toHaveLength(1));
    },
  ],
  [
    "audio, error",
    async () => {
      await view(msg({ id: "s6", format: "audio", media: file("audio", { mime: "audio/ogg", filename: "nota.ogg" }) }));
      await fireEvent.press(screen.getByRole("button", { name: "Reproducir nota.ogg" }));
      await waitFor(() => expect(mockPlayers).toHaveLength(1));
      await act(async () => mockPlayers[0]!.emit("statusChange", { status: "error" }));
    },
  ],
  ["audio, partial", () => view(msg({ id: "s7", format: "audio", media: file("audio", { mime: "audio/wav", filename: "nota.wav" }) }))],
  ["video, before playing", () => view(msg({ id: "s8", format: "video", media: file("video", { mime: "video/mp4" }) }))],
  [
    "video, error",
    async () => {
      await view(msg({ id: "s9", format: "video", media: file("video", { mime: "video/mp4", filename: "clip.mp4" }) }));
      await fireEvent.press(screen.getByRole("button", { name: "Reproducir clip.mp4" }));
      await waitFor(() => expect(mockPlayers).toHaveLength(1));
      await act(async () => mockPlayers[0]!.emit("statusChange", { status: "error" }));
    },
  ],
  ["video, partial", () => view(msg({ id: "s10", format: "video", media: file("video", { mime: "video/x-msvideo", filename: "boda.avi" }) }))],
  ["document", () => view(msg({ id: "s11", format: "document", media: file("document", { mime: "application/pdf", filename: "menu.pdf" }) }))],
  ["place", () => view(msg({ id: "s12", format: "location", details: { name: "X", map_url: "https://www.google.com/maps/search/?api=1&query=1,2" } }))],
  ["shared post", () => view(msg({ id: "s13", format: "shared", details: { url: "https://instagram.com/p/1" } }))],
  [
    "the agent's buttons with a link",
    () => view(msg({ id: "s14", direction: "outbound", author: agent, format: "interactive", details: { body: "¿Reservamos?", cta: { text: "Ir", url: "https://example.com" } } })),
  ],
];

const bubbleActions = () => (screen.getByTestId("message-bubble").props.accessibilityActions ?? []) as { name: string; label: string }[];
const controls = () => {
  const bubble = screen.getByTestId("message-bubble");
  return [...within(bubble).queryAllByRole("button"), ...within(bubble).queryAllByRole("link")];
};

describe("T037: VoiceOver and TalkBack reach every control of a format (7.2)", () => {
  it.each(STATES)("%s: each control is also an action of the bubble, with the same words, and no action twice", async (_, setup) => {
    await setup();
    const actions = bubbleActions();
    const labels = controls().map((c) => c.props.accessibilityLabel as string);
    expect(labels.length).toBeGreaterThan(0);
    expect(labels.filter((l) => !actions.some((a) => a.label === l))).toEqual([]);
    expect(new Set(actions.map((a) => a.name)).size).toBe(actions.length);
  });

  it("the partial state is said, and its only way out — «Abrir» — is the bubble's action", async () => {
    await view(msg({ id: "p1", format: "video", media: file("video", { mime: "video/x-msvideo", filename: "boda.avi" }) }));
    expect(spoken()).toContain("Este formato no se reproduce aquí");
    expect(bubbleActions()).toEqual([{ name: "open", label: "Abrir boda.avi" }]);
    await view(msg({ id: "p2", format: "audio", media: file("audio", { mime: "audio/wav" }) }), { t: en, locale: "en" });
    expect(spoken()).toContain("This format can't be played here");
  });

  it("in the error state the actions are «Reintentar» and «Abrir», in the order they are drawn", async () => {
    await STATES.find(([name]) => name === "video, error")![1]();
    expect(bubbleActions().map((a) => a.name)).toEqual(["retry", "open"]);
  });
});

describe("T037: every control reaches the platform's minimum both ways (7.2: 44 pt on iOS, 48 dp on Android)", () => {
  type Box = { minHeight?: number; height?: number; minWidth?: number; width?: number };
  const reach = (el: { props: { style?: unknown; hitSlop?: { top?: number; bottom?: number; left?: number; right?: number } } }) => {
    const s = Object.assign({}, ...[el.props.style].flat(3).filter(Boolean)) as Box;
    const slop = el.props.hitSlop ?? {};
    return {
      tall: Math.max(s.minHeight ?? 0, s.height ?? 0) + (slop.top ?? 0) + (slop.bottom ?? 0),
      wide: Math.max(s.minWidth ?? 0, s.width ?? 0) + (slop.left ?? 0) + (slop.right ?? 0),
    };
  };
  it.each(STATES)("%s", async (_, setup) => {
    await setup();
    for (const el of controls()) {
      const { tall, wide } = reach(el);
      expect({ control: el.props.accessibilityLabel, tall: tall >= MIN_TARGET, wide: wide >= MIN_TARGET }).toEqual({ control: el.props.accessibilityLabel, tall: true, wide: true });
    }
  });
});

// ── contrast, from the generated tokens (alpha over its ground) ───────────
const channels = (hex: string) => {
  const h = hex.replace("#", "");
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)).concat(h.length === 8 ? parseInt(h.slice(6, 8), 16) / 255 : 1);
};
const over = (fg: string, ground: number[], alpha?: number) => {
  const [r, g, b, a0] = channels(fg) as [number, number, number, number];
  const a = alpha ?? a0;
  const [R, G, B] = ground as [number, number, number];
  return [r * a + R * (1 - a), g * a + G * (1 - a), b * a + B * (1 - a)];
};
const luminance = ([r, g, b]: number[]) =>
  [r!, g!, b!].map((c) => (c / 255 <= 0.03928 ? c / 255 / 12.92 : ((c / 255 + 0.055) / 1.055) ** 2.4)).reduce((sum, c, i) => sum + c * [0.2126, 0.7152, 0.0722][i]!, 0);
const ratio = (a: number[], b: number[]) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
};

describe("T037: the formats read on every bubble, light and dark (1.4.3, 1.4.11)", () => {
  const cases = (["light", "dark"] as const).flatMap((scheme) => Object.keys(LOOK).map((look) => [scheme, look as keyof typeof LOOK] as const));
  it.each(cases)("%s, %s bubble", (scheme, look) => {
    const c = tokens[scheme] as Record<string, string>;
    const l = LOOK[look];
    const bubble = over(c[l.bg]!, over(c.background!, [0, 0, 0]));
    const inset = over(c[l.inset]!, bubble);
    const ink = over(c[l.text]!, inset);
    expect({
      // A card's own words and its quiet line (an address, the footer of the agent's buttons): 13 pt text.
      words: ratio(ink, inset) >= 4.5,
      quiet: ratio(over(c[l.meta]!, inset), inset) >= 4.5,
      // A button's edge on its card («Reintentar», «Abrir»), and a voice note's progress on its track.
      edge: ratio(ink, inset) >= 3,
      progress: ratio(ink, over(c[l.text]!, inset, TRACK_INK)) >= 3,
    }).toEqual({ words: true, quiet: true, edge: true, progress: true });
  });

  it("the components draw with those roles", async () => {
    await view(msg({ direction: "outbound", author: agent, format: "location", details: { name: "Spa", address: "Calle 1" } }));
    expect(StyleSheetFlat(screen.getByTestId("format-location")).backgroundColor).toBe(tokens.light[LOOK.agent.inset]);
    const me = { kind: "member" as const, name: "Luis", is_me: true };
    await view(msg({ id: "mine", direction: "outbound", author: me, format: "audio", media: file("audio", { mime: "audio/wav", filename: "n.wav" }) }));
    expect(StyleSheetFlat(screen.getByRole("button", { name: "Abrir n.wav" })).borderColor).toBe(tokens.light.primaryForeground);
    await view(msg({ id: "mine2", direction: "outbound", author: me, format: "audio", media: file("audio", { mime: "audio/ogg" }) }));
    await fireEvent.press(screen.getByRole("button", { name: "Reproducir Audio" }));
    const track = StyleSheetFlat(await screen.findByTestId("audio-track"));
    expect({ color: track.backgroundColor, opacity: track.opacity }).toEqual({ color: tokens.light.primaryForeground, opacity: TRACK_INK });
  });
});

function StyleSheetFlat(el: { props: { style?: unknown } }): Record<string, unknown> {
  return Object.assign({}, ...[el.props.style].flat(3).filter(Boolean)) as Record<string, unknown>;
}
