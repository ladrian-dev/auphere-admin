/**
 * La API simulada de la spec 103 (la Bandeja muestra cada formato), solo para
 * `bandeja-formatos.config.ts`.
 *
 * Una persona del cliente «Spa Jemma» con Bandeja, y una conversación con un
 * mensaje de cada formato, con la forma del contrato
 * (`specs/103-bandeja-multiformato/contracts/inbox-thread.md`). Los archivos se
 * sirven de verdad, con rangos (`206`) como la API (D5): una imagen, un audio
 * WAV y un vídeo WebM de 1 KB.
 *
 * - `GET /__test/state` enseña las peticiones de archivos que llegaron, con su
 *   `Range` y la respuesta (también las que dieron `404`).
 *
 * No verifica tokens: no es la puerta, es el otro lado del cable.
 */
import { deflateSync } from "node:zlib";
import { createServer } from "node:http";

const PORT = Number(process.env.MOCK_API_PORT ?? 8723);
const CONV = "00000000-0000-4000-8000-000000000c03";
const AGENT = "00000000-0000-4000-8000-0000000000a9";
const id = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;

const base = {
  user_id: "00000000-0000-4000-8000-0000000000e5",
  locale: "es",
  access: "ok",
  membership_id: "00000000-0000-4000-8000-0000000000e3",
  partner_id: "00000000-0000-4000-8000-0000000000e4",
  partner_slug: "autprod",
  partner_name: "Autprod",
  partner_status: "active",
  permissions: [],
  console_enabled: true,
};
const MODULES = ["panel", "inbox"];
const CLIENT = { ...base, email: "jemma@spa.example", display_name: "Jemma", role: "client", kind: "client", client_name: "Spa Jemma", modules: MODULES };

// ── los archivos ────────────────────────────────────────────────────────

function crc32(buf) {
  let c = ~0;
  for (const b of buf) {
    c ^= b;
    for (let k = 0; k < 8; k++) c = (c >>> 1) ^ (0xedb88320 & -(c & 1));
  }
  return ~c >>> 0;
}
/** Un PNG de `w`×`h` de un solo color, escrito a mano (sin dependencias). */
function png(w, h, [r, g, b]) {
  const chunk = (type, data) => {
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length);
    const td = Buffer.concat([Buffer.from(type), data]);
    const crc = Buffer.alloc(4);
    crc.writeUInt32BE(crc32(td));
    return Buffer.concat([len, td, crc]);
  };
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(w, 0);
  ihdr.writeUInt32BE(h, 4);
  ihdr[8] = 8;
  ihdr[9] = 2;
  const row = Buffer.concat([Buffer.from([0]), Buffer.from(Array.from({ length: w }, () => [r, g, b]).flat())]);
  const raw = Buffer.concat(Array.from({ length: h }, () => row));
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", ihdr), chunk("IDAT", deflateSync(raw)), chunk("IEND", Buffer.alloc(0))]);
}
/** Un segundo de silencio en WAV (8 kHz, 8 bits, mono): lo reproduce cualquier navegador. */
function wav(seconds = 1) {
  const n = 8000 * seconds;
  const h = Buffer.alloc(44);
  h.write("RIFF", 0);
  h.writeUInt32LE(36 + n, 4);
  h.write("WAVEfmt ", 8);
  h.writeUInt32LE(16, 16);
  h.writeUInt16LE(1, 20);
  h.writeUInt16LE(1, 22);
  h.writeUInt32LE(8000, 24);
  h.writeUInt32LE(8000, 28);
  h.writeUInt16LE(1, 32);
  h.writeUInt16LE(8, 34);
  h.write("data", 36);
  h.writeUInt32LE(n, 40);
  return Buffer.concat([h, Buffer.alloc(n, 128)]);
}
/** Dos segundos de VP8 a 64 × 64 (cuatro colores), hecho con el ffmpeg de Playwright. */
const WEBM = Buffer.from("GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAAPYEU2bdLpNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHWTbuMU6uEElTDZ1OsggEnTbuMU6uEHFO7a1OsggOL7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmsCrXsYMPQkBNgIxMYXZmNjEuMS4xMDBXQYxMYXZmNjEuMS4xMDBEiYhAn0AAAAAAABZUrmvMrgEAAAAAAABD14EBc8WI5gWaqzSZm4icgQAitZyDdW5kiIEAhoVWX1ZQOIOBASPjg4QO5rKA4JSwgUC6gUCagQJVsIhVt4ECVbiBAhJUw2f6c3OfY8CAZ8iZRaOHRU5DT0RFUkSHjExhdmY2MS4xLjEwMHNz1WPAi2PFiOYFmqs0mZuIZ8igRaOHRU5DT0RFUkSHk0xhdmM2MS4zLjEwMCBsaWJ2cHhnyKFFo4hEVVJBVElPTkSHkzAwOjAwOjAyLjAwMDAwMDAwMAAfQ7Z1Qd/ngQCjv4EAAIBQAwCdASpAAEAAAEcIhYWIhYSIAgICdaoCBsZG/VBakJgCmAD+645f4tpHQpkP/2Mr/7GV/9jK/9iPAKO0gQD6AJECAAEQEAAYB0gIG7hf8wAwpVPpPqIA/vk2z/+rtvq7b6u2/6u2/9CT8En4JP3AAKPEgQH0gJADAJ0BKkAAQAAARwiFhYiFhIgCAgJ1qgP4AgboSjAVZEHuzE4A/u/eX/+YAfMAPmAH/MAP/v2l77S99pf6hACjr4EC7gBRAgABEBAAGAAZ1n/0ACzhPpPqUQD+8PGr/wq3DEM1X/7R9+0fftH3/tBIo7+BA+iAUAMAnQEqQABAAABHCIWFiIWEiAICAnWqAgbGRv1QWpCYApgA/uuOX+LaR0KZD/9jK/+xlf/Yyv/YjwCjtIEE4gCRAgABEBAAGAdICBu4X/MAMKVT6T6iAP75Ns//q7b6u2+rtv+rtv/Qk/BJ+CT9wACjxIEF3ICQAwCdASpAAEAAAEcIhYWIhYSIAgICdaoD+AIG6EowFWRB7sxOAP7v3l//mAHzAD5gB/zAD/79pe+0vfaX+oQAo6+BBtYAUQIAARAQABgAGdZ/9AAs4T6T6lEA/vDxq/8KtwxDNV/+0fftH37R9/7QSBxTu2vIu4+zgQC3iveBAfGCAabwgQO7kLOCAfS3iveBAfGCAabwgXq7kLOCA+i3iveBAfGCAabwgfG7kbOCBdy3i/eBAfGCAabwggFo", "base64");

const IMG = id(101);
const STICKER = id(102);
const AUDIO = id(103);
const VIDEO = id(104);
const DOC = id(105);
const STORY = id(112);
const UNPLAYABLE = id(121);
const FILES = {
  [IMG]: { type: "image/png", body: png(220, 148, [46, 125, 90]) },
  [STICKER]: { type: "image/png", body: png(128, 128, [230, 170, 40]) },
  [AUDIO]: { type: "audio/wav", body: wav(1) },
  [VIDEO]: { type: "video/webm", body: WEBM },
  [DOC]: { type: "application/pdf", body: Buffer.from("%PDF-1.4\n%%EOF\n") },
  [STORY]: { type: "image/png", body: png(90, 160, [120, 60, 160]) },
  [UNPLAYABLE]: { type: "video/3gpp", body: Buffer.alloc(64) },
};

// ── la conversación ─────────────────────────────────────────────────────

const CONTACT = { kind: "contact", name: null, is_me: false };
const AGENT_AUTHOR = { kind: "agent", name: null, is_me: false };
const media = (kind, o = {}) => ({ kind, filename: null, transcript: null, mime: null, size_bytes: null, stored: true, ...o });
let minute = 0;
function msg(n, o) {
  minute += 1;
  return {
    type: "message",
    id: id(n),
    at: new Date(Date.UTC(2026, 11, 11, 9, minute)).toISOString(),
    direction: "inbound",
    author: CONTACT,
    text: "",
    media: null,
    delivery: null,
    failure_reason: null,
    kind: null,
    detail: null,
    format: "text",
    details: null,
    quote: null,
    reactions: [],
    no_reply_reason: null,
    edited: false,
    deleted: false,
    ...o,
  };
}

function thread() {
  minute = 0;
  return [
    msg(100, { text: "Hola, ¿abren el sábado? Os mando lo que quiero.", reactions: [{ emoji: "👍", author: AGENT_AUTHOR }] }),
    msg(101, { format: "image", text: "así lo quiero", media: media("image", { filename: "foto.png", mime: "image/png", size_bytes: 1200 }) }),
    msg(102, { format: "sticker", media: media("sticker", { mime: "image/png" }) }),
    msg(103, { format: "audio", media: media("audio", { mime: "audio/wav", size_bytes: 8044, transcript: "Quería saber el precio del corte" }) }),
    msg(104, { format: "video", media: media("video", { filename: "clip.webm", mime: "video/webm", size_bytes: WEBM.length }) }),
    msg(105, { format: "document", media: media("document", { filename: "presupuesto-de-la-boda-de-maria.pdf", mime: "application/pdf", size_bytes: 1258291 }) }),
    msg(106, {
      format: "location",
      text: "Ubicación: Casa",
      details: { name: "Casa de Ana", address: "Av.Principal1,LosPalosGrandes,Caracas,Miranda,Venezuela,EdificioTorreEmpresarialPisoDieciochoOficina18B", map_url: "https://www.google.com/maps/search/?api=1&query=10.492600,-66.852800" },
    }),
    msg(107, {
      format: "contacts",
      text: "Contacto: Luis P",
      details: { contacts: [{ name: "Luis Pérez", phones: ["+34 600 111 222", "+34 600 333 444"] }, { name: "Eva", phones: [] }, { name: "Maria.Fernanda.de.los.Angeles.Gutierrez-Villanueva@peluqueria-y-estetica-integral.example.com", phones: [] }] },
    }),
    msg(108, { format: "interactive_reply", text: "Sí, confirmo", details: { title: "Sí, confirmo" } }),
    msg(109, {
      format: "order",
      text: "Pedido",
      details: {
        items: [
          { product_id: "2291", quantity: 2, price: "10.5", currency: "EUR" },
          { product_id: "1180", quantity: 1, price: "4", currency: "EUR" },
          { product_id: "7702", quantity: 3, price: null, currency: null },
          { product_id: "9001", quantity: 1, price: null, currency: null },
        ],
        total: { amount: "25.0", currency: "EUR" },
      },
    }),
    msg(110, { format: "shared", text: "mira esto", details: { url: "https://www.instagram.com/p/ABC/", caption: "mira esto" } }),
    msg(111, { format: "shared", text: "Publicación compartida", details: { url: "javascript:alert(1)", caption: null } }),
    msg(112, {
      format: "story",
      text: "Te mencionó en una historia",
      details: { url: "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=13", relation: "mention", caption: null },
      media: media("image", { mime: "image/png" }),
    }),
    // La historia sin copia (D8): la descarga falló. `kind="document"` para la 1.3.1,
    // `stored=false` y nada más; no está en `FILES`, porque nadie la tiene que pedir.
    msg(124, {
      format: "story",
      text: "¡qué lindo!",
      details: { url: "https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=14", relation: "reply", caption: "¡qué lindo!" },
      media: media("document", { stored: false }),
    }),
    msg(113,{ format: "unsupported", text: "Encuesta (no se puede ver aquí)", details: { what: "Encuesta" } }),
    msg(114, { format: "text", text: "sí, esa", quote: { text: "¿Te viene bien el corte del sábado a las 10?", author: AGENT_AUTHOR, missing: false, deleted: false }, edited: true }),
    msg(115, { format: "text", text: "y la otra", quote: { text: null, author: null, missing: true, deleted: false } }),
    msg(116, { format: "text", text: "El cliente eliminó este mensaje", deleted: true, unsent: true }),
    msg(117, { format: "edit", text: "El cliente editó un mensaje", no_reply_reason: "edit" }),
    msg(118, { format: "reaction", text: "Reaccionó 👍 a un mensaje", no_reply_reason: "reaction" }),
    msg(119, { format: "text", text: "ok gracias, eso es todo", no_reply_reason: "closing" }),
    msg(120, { format: "video", media: media("video", { filename: "grande.mp4", mime: "video/mp4", stored: false }) }),
    msg(121, { format: "video", media: media("video", { filename: "clip.3gp", mime: "video/3gpp", size_bytes: 64 }) }),
    msg(122, { format: "text", text: "مرحبا، هل أنتم مفتوحون يوم السبت؟ 👩🏽‍💻👨‍👩‍👧‍👦" }),
    msg(123, { format: "text", text: "¿y para el sábado?", comment: true }),
    msg(130, {
      direction: "outbound",
      author: AGENT_AUTHOR,
      delivery: "read",
      format: "interactive",
      text: "¿Te viene bien el lunes?\nSí · No",
      details: {
        body: "¿Te viene bien el lunes?",
        header: null,
        footer: "Spa Jemma",
        options: ["Sí", "No", "Otro día"],
        cta: { text: "Ver horarios", url: "https://spa.example/horarios" },
      },
      reactions: [{ emoji: "❤️", author: CONTACT }],
    }),
    msg(131, {
      direction: "outbound",
      author: AGENT_AUTHOR,
      delivery: "delivered",
      format: "template",
      text: "Plantilla «recordatorio»: Ana, mañana",
      details: { name: "recordatorio_cita", values: [{ name: "nombre", value: "Ana" }, { name: "fecha", value: "mañana a las 10:00" }] },
    }),
    msg(132, {
      direction: "outbound",
      author: AGENT_AUTHOR,
      delivery: "sent",
      format: "location",
      text: "Ubicación: Spa Jemma",
      details: { name: "Spa Jemma", address: "Calle 3, Altamira", map_url: "https://www.google.com/maps/search/?api=1&query=10.500000,-66.850000" },
    }),
    msg(133, { direction: "outbound", author: AGENT_AUTHOR, delivery: "sent", format: "image", text: "", media: media("image", { filename: "carta.png", mime: "image/png" }) }),
  ];
}

function conversation() {
  return {
    id: CONV,
    contact: { name: "Ana Pérez", handle: "+58 412 111 2222", initials: "AP" },
    channel: { kind: "whatsapp" },
    agent: { id: AGENT, name: "Agente" },
    state: "agent",
    waiting: null,
    assignee: null,
    last_message: { at: "2026-12-11T09:33:00Z", author: AGENT_AUTHOR, preview: "Foto", has_media: true, format: "image" },
    unread: false,
    tags: [],
  };
}

function detail() {
  return {
    id: CONV,
    state: "agent",
    assignee: null,
    agent: { id: AGENT, name: "Agente" },
    control_version: 1,
    window: { open: true, closes_at: "2026-12-12T09:00:00Z" },
    channel: { kind: "whatsapp", connected: true },
    contact: { name: "Ana Pérez", handle: "+58 412 111 2222", first_message_at: "2026-11-20T10:00:00Z", conversations: 2, username: null },
    summary: null,
    waiting_reason: null,
    waiting_since: null,
    tags: [],
    note: { body: "", updated_at: null },
    activity: [],
  };
}

// ── el servidor ─────────────────────────────────────────────────────────

const state = { media: [] };

function send(res, status, body, headers = {}) {
  res.writeHead(status, { "content-type": "application/json", "cache-control": "no-store", ...headers });
  res.end(body === undefined || status === 204 ? "" : JSON.stringify(body));
}

/** Como `read_media` con la D5: `206` con `Content-Range` si piden un rango, `416` si no cabe, `200` si no piden. */
function file(req, res, messageId) {
  const f = FILES[messageId];
  if (!f) {
    // También se apunta: «nadie pidió este archivo» tiene que poder fallar.
    state.media.push({ id: messageId, range: req.headers.range ?? null, status: 404 });
    return send(res, 404, { detail: "Unknown media" });
  }
  const size = f.body.length;
  const common = {
    "content-type": f.type,
    "accept-ranges": "bytes",
    "content-disposition": "inline",
    "cache-control": "private, max-age=300",
    "x-content-type-options": "nosniff",
    "content-security-policy": "sandbox; default-src 'none'",
  };
  const range = req.headers.range;
  const m = range ? /^bytes=(\d*)-(\d*)$/.exec(range) : null;
  if (range && m) {
    let start = m[1] === "" ? size - Number(m[2]) : Number(m[1]);
    let end = m[1] === "" || m[2] === "" ? size - 1 : Math.min(Number(m[2]), size - 1);
    if (start < 0) start = 0;
    if (start >= size || start > end) {
      state.media.push({ id: messageId, range, status: 416 });
      res.writeHead(416, { "content-range": `bytes */${size}`, "content-type": "application/json" });
      return res.end(JSON.stringify({ detail: "Range not satisfiable" }));
    }
    state.media.push({ id: messageId, range, status: 206 });
    res.writeHead(206, { ...common, "content-range": `bytes ${start}-${end}/${size}`, "content-length": String(end - start + 1) });
    return res.end(f.body.subarray(start, end + 1));
  }
  state.media.push({ id: messageId, range: null, status: 200 });
  res.writeHead(200, { ...common, "content-length": String(size) });
  return res.end(f.body);
}

async function lite(req, res, path) {
  const route = `${req.method} ${path}`;
  if (route === "GET /console/lite/me")
    return send(res, 200, {
      user: { email: CLIENT.email, name: "Jemma" },
      client: { name: "Spa Jemma", modules: MODULES },
      balance_contact: { kind: "partner", name: "Autprod" },
      agents: [{ id: AGENT, name: "Agente" }],
      channels: [{ kind: "whatsapp", connected: true }],
      nav: MODULES,
      business: { timezone: "America/Caracas", hours: null, hours_label: null },
    });
  if (route === "GET /console/lite/notifications/unread-count") return send(res, 200, { unread: 0 });
  if (route === "GET /console/lite/notifications") return send(res, 200, { items: [], next_cursor: null, unread: 0 });
  if (route === "GET /console/lite/inbox/counts") return send(res, 200, { unread: 0, waiting: 0 });
  if (route === "GET /console/lite/inbox/stream") {
    res.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-store", connection: "keep-alive" });
    res.write("event: ready\ndata: {}\n\n");
    const ping = setInterval(() => res.write("event: ping\ndata: {}\n\n"), 15_000);
    req.on("close", () => clearInterval(ping));
    return;
  }
  if (route === "GET /console/lite/inbox/conversations")
    return send(res, 200, { items: [conversation()], next_cursor: null, counts: { unread: 0, waiting: 0 }, has_any: true, channel_kinds: ["whatsapp"] });
  const media = path.match(/^\/console\/lite\/inbox\/messages\/([0-9a-f-]{36})\/media$/);
  if (media && req.method === "GET") return file(req, res, media[1]);
  const post = path.match(/^\/console\/lite\/inbox\/conversations\/([0-9a-f-]{36})\/messages\/([0-9a-f-]{36})\/post$/);
  if (post && req.method === "GET")
    return send(res, 200, { text: "Nuevo horario de sábados", image_url: "https://scontent.cdninstagram.com/v/post.jpg", permalink: "https://www.instagram.com/p/POST/" });
  const one = path.match(/^\/console\/lite\/inbox\/conversations\/([0-9a-f-]{36})(\/messages|\/read)?$/);
  if (one && one[1] === CONV) {
    if (req.method === "GET" && !one[2]) return send(res, 200, detail());
    if (req.method === "GET" && one[2] === "/messages") return send(res, 200, { items: thread(), next_before: null });
    if (req.method === "POST" && one[2] === "/read") return send(res, 204, null);
  }
  if (route === "GET /console/lite/inbox/settings") return send(res, 200, { autoclose_hours: null });
  if (route === "GET /console/lite/inbox/replies") return send(res, 200, []);
  if (route === "GET /console/lite/inbox/tags") return send(res, 200, { tags: [] });
  return send(res, 404, { detail: "Not Found" });
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url ?? "/", `http://127.0.0.1:${PORT}`);
  const path = url.pathname;
  const route = `${req.method} ${path}`;
  process.stderr.write(`[formatos-mock] ${route}${req.headers.range ? ` ${req.headers.range}` : ""}\n`);
  try {
    if (route === "GET /health") return send(res, 200, { status: "ok" });
    if (route === "GET /__test/state") return send(res, 200, state);
    if (route === "POST /__test/reset") {
      state.media = [];
      return send(res, 200, { ok: true });
    }
    if (route === "POST /console/auth/session") {
      for await (const _ of req) void _;
      return send(res, 200, { principal: CLIENT });
    }
    if (path.startsWith("/console/lite/")) return await lite(req, res, path);
    return send(res, 404, { detail: "Not Found" });
  } catch (err) {
    process.stderr.write(`[formatos-mock] ${route} failed: ${err?.stack ?? err}\n`);
    if (!res.headersSent) send(res, 500, { detail: "mock error" });
  }
});

server.listen(PORT, "127.0.0.1", () => process.stderr.write(`[formatos-mock] listening on ${PORT}\n`));
