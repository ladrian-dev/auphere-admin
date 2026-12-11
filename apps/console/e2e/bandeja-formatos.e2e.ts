import { parseColor, ratioOn } from "@nexus/ui/lib/contrast";
import { expect, test, type Page } from "@playwright/test";

import { auditView, overflowOffenders } from "./audit";

/**
 * Spec 103 (T021; requisitos 6.3, 7.2 y 7.3) — la Bandeja pinta cada formato:
 *
 *   pnpm exec playwright test -c e2e/bandeja-formatos.config.ts
 *
 * Contra `bandeja-formatos-mock.mjs`: una conversación con un mensaje de cada
 * formato, y los archivos de verdad (una imagen, un WAV y un WebM) servidos con
 * rangos. Lo que aquí se mide y Vitest no puede: el `206` a través del proxy,
 * las áreas táctiles y el contraste pintados, los dos temas y el zoom.
 */

const API = "http://127.0.0.1:8723";
const CONV = "00000000-0000-4000-8000-000000000c03";
const VIDEO = "00000000-0000-4000-8000-000000000104";
const AUDIO = "00000000-0000-4000-8000-000000000103";
const STORY = "00000000-0000-4000-8000-000000000112";
/** La historia sin copia (D8): `format="story"`, `media.kind="document"` y `stored=false`. */
const STORY_LOST = "00000000-0000-4000-8000-000000000124";
const INBOX = `/inbox?c=${CONV}`;
/** Decisión 6: la imagen de la publicación comentada sigue viniendo del CDN de Meta. */
const POST_IMAGE = "https://scontent.cdninstagram.com/v/post.jpg";
// 1 × 1 px PNG: lo que «devuelve» el CDN de Meta en la prueba, sin salir a la red.
const PIXEL = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");

type MediaHit = { id: string; range: string | null; status: number };
async function mediaHits(page: Page): Promise<MediaHit[]> {
  return ((await (await page.request.get(`${API}/__test/state`)).json()) as { media: MediaHit[] }).media;
}

/** Lo que el navegador pide a la ruta de archivos de la Bandeja para un mensaje, desde ahora. */
function mediaRequestsFor(page: Page, messageId: string): string[] {
  const seen: string[] = [];
  page.on("request", (req) => {
    if (new URL(req.url()).pathname === `/api/lite/inbox/media/${messageId}`) seen.push(req.url());
  });
  return seen;
}

/** La burbuja de la historia sin copia: la única con un aviso `data-format="file"`. */
const lostStoryBubble = (page: Page) => page.locator("[data-slot='message-bubble']", { has: page.locator("[data-format='file']") });

async function openThread(page: Page) {
  await page.route(POST_IMAGE, (route) => route.fulfill({ status: 200, contentType: "image/png", body: PIXEL }));
  await page.goto(INBOX);
  await expect(page.getByRole("log", { name: "Mensajes" })).toBeVisible({ timeout: 90_000 });
  await expect(page.getByRole("group", { name: "Ubicación" }).first()).toBeVisible();
}

test.beforeEach(async ({ page }) => {
  await page.request.post(`${API}/__test/reset`);
});

test.describe("La Bandeja con todos los formatos (T021)", () => {
  test("cada formato con su forma, sin corchetes, y el vídeo llega con rangos por el proxy", async ({ page }) => {
    const lostRequests = mediaRequestsFor(page, STORY_LOST);
    await openThread(page);
    const log = page.getByRole("log", { name: "Mensajes" });
    expect(await log.textContent()).not.toMatch(/[[\]]/);

    await expect(log.getByRole("img", { name: "foto.png" })).toBeVisible();
    await expect(log.getByText("así lo quiero")).toBeVisible();
    await expect(log.getByRole("img", { name: "Sticker" })).toBeVisible();
    await expect(log.getByRole("group", { name: "Documento" })).toContainText("PDF · 1,2 MB");
    await expect(log.getByRole("group", { name: "Contacto compartido" })).toContainText("+34 600 333 444");
    await expect(log.getByRole("group", { name: "Pedido" })).toContainText("y 1 más");
    await expect(log.getByRole("group", { name: "Pedido" })).toContainText("Total: 25,00 €");
    await expect(log.getByText("Eligió: Sí, confirmo")).toBeVisible();
    await expect(log.getByText("Encuesta · No se puede ver aquí")).toBeVisible();
    await expect(log.getByText("Mensaje anterior")).toBeVisible();
    await expect(log.getByText("El cliente eliminó este mensaje")).toBeVisible();
    await expect(log.getByText("El agente no respondió: el cliente cerró la conversación")).toBeVisible();
    // Sin copia, dos: el vídeo que no cabía, con su tipo, y la historia (D8), con un nombre neutro.
    await expect(log.getByText("No se pudo descargar el archivo")).toHaveCount(2);
    await expect(log.getByRole("group", { name: "Vídeo" }).filter({ hasText: "No se pudo descargar el archivo" })).toBeVisible();
    await expect(log.getByRole("group", { name: "Archivo", exact: true })).toContainText("No se pudo descargar el archivo");
    await expect(log.getByRole("link", { name: "Descargar clip.3gp" })).toBeVisible();
    await expect(log.getByRole("list", { name: "Opciones" }).getByRole("listitem")).toHaveCount(3);
    await expect(log.getByText("Reaccionó")).toHaveCount(0);
    // El enlace que no es http(s) se lee, pero no se pulsa (6.4).
    await expect(log.getByText("javascript:alert(1)")).toBeVisible();
    await expect(log.locator('a[href^="javascript:"]')).toHaveCount(0);
    for (const link of await log.locator('a[target="_blank"]').all()) {
      // `noreferrer` ya implica `noopener` (HTML): el enlace del post comentado (spec 030) lleva solo ese.
      expect(await link.getAttribute("rel")).toMatch(/\bno(opener|referrer)\b/);
      expect(await link.getAttribute("href")).toMatch(/^(https:\/\/|\/api\/lite\/inbox\/media\/)/);
    }

    // El vídeo y el audio cargan sus metadatos por la ruta de la Bandeja, con `Range` y `206` (D5).
    const video = log.locator("video");
    await video.scrollIntoViewIfNeeded();
    await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.readyState), { timeout: 30_000 }).toBeGreaterThanOrEqual(1);
    expect(await video.evaluate((v: HTMLVideoElement) => v.duration)).toBeGreaterThan(0);
    await expect.poll(async () => (await mediaHits(page)).some((h) => h.id === VIDEO && h.range !== null && h.status === 206)).toBe(true);
    const audio = log.locator("audio");
    await expect.poll(() => audio.evaluate((a: HTMLAudioElement) => a.readyState), { timeout: 30_000 }).toBeGreaterThanOrEqual(1);
    expect(await audio.evaluate((a: HTMLAudioElement) => a.duration)).toBeCloseTo(1, 1);
    expect((await mediaHits(page)).some((h) => h.id === AUDIO)).toBe(true);
    // Saltar: un rango que no empieza en 0 llega entero por el proxy.
    const res = await page.request.get(`/api/lite/inbox/media/${VIDEO}`, { headers: { Range: "bytes=100-199" } });
    expect(res.status()).toBe(206);
    expect(res.headers()["content-range"]).toMatch(/^bytes 100-199\/\d+$/);
    expect(res.headers()["accept-ranges"]).toBe("bytes");
    expect(res.headers()["content-length"]).toBe("100");
    expect((await res.body()).length).toBe(100);
    // Sin esqueletos cuando todo llegó: las imágenes son `loading="lazy"`, así que se pasa por cada una.
    for (const file of await log.locator("[data-format='image'], [data-format='sticker']").all()) await file.scrollIntoViewIfNeeded();
    await expect.poll(() => log.locator("[data-format] [data-slot='skeleton']").count(), { timeout: 30_000 }).toBe(0);
    // Con todo lo demás ya cargado, la historia sin copia no se pidió: ni el navegador ni la API.
    expect(lostRequests).toEqual([]);
    expect((await mediaHits(page)).filter((h) => h.id === STORY_LOST)).toEqual([]);
  });

  test("ninguna petición a otro origen al abrir la conversación, salvo la imagen del post comentado (6.3)", async ({ page }) => {
    const outside: string[] = [];
    page.on("request", (req) => {
      const url = new URL(req.url());
      if (url.origin !== "http://localhost:3123" && !url.protocol.startsWith("data")) outside.push(req.url());
    });
    await openThread(page);
    await expect(page.getByText("Nuevo horario de sábados")).toBeVisible();
    await page.getByRole("log", { name: "Mensajes" }).evaluate((el) => el.scrollTo(0, 0));
    await page.waitForLoadState("networkidle").catch(() => undefined);
    expect(outside.filter((u) => u !== POST_IMAGE)).toEqual([]);
  });

  test("con «Reducir movimiento», el sticker es un fotograma quieto (7.3)", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await openThread(page);
    const sticker = page.getByRole("img", { name: "Sticker" });
    await expect(sticker).toBeVisible();
    // El primer pintado del servidor no sabe la preferencia: se espera al del navegador.
    await expect.poll(() => page.getByRole("img", { name: "Sticker" }).evaluate((el) => el.tagName)).toBe("CANVAS");
    // Se pintó: el centro del lienzo no está vacío.
    await expect
      .poll(() =>
        sticker.evaluate((c: HTMLCanvasElement) => {
          const px = c.getContext("2d")!.getImageData(c.width / 2, c.height / 2, 1, 1).data;
          return px[3];
        }),
      )
      .toBeGreaterThan(0);
  });
});

/**
 * La historia sin copia (6.1, D8; `contracts/inbox-thread.md`): la API manda
 * `kind="document"` y `stored=false`, y la consola decide por `format="story"`.
 * Un nombre neutro, «No se pudo descargar el archivo», sin reproductor ni enlace,
 * y nada se pide. En los dos idiomas de la consola (la cookie manda sobre la cuenta).
 */
const LOST_STORY_COPY = [
  { locale: "es", log: "Mensajes", neutral: "Archivo", missing: "No se pudo descargar el archivo", story: "Historia", document: "Documento" },
  { locale: "en", log: "Messages", neutral: "File", missing: "The file couldn't be downloaded", story: "Story", document: "Document" },
] as const;

test.describe("La historia sin copia (D8)", () => {
  for (const copy of LOST_STORY_COPY) {
    test(`un aviso con nombre neutro, sin reproductor ni enlace, y nada se pide (${copy.locale})`, async ({ page, context }) => {
      await context.addCookies([{ name: "nexus-console.locale", value: copy.locale, domain: "localhost", path: "/" }]);
      const lostRequests = mediaRequestsFor(page, STORY_LOST);
      await page.route(POST_IMAGE, (route) => route.fulfill({ status: 200, contentType: "image/png", body: PIXEL }));
      await page.goto(INBOX);
      await expect(page.locator("html")).toHaveAttribute("lang", copy.locale);
      const log = page.getByRole("log", { name: copy.log });
      await expect(log).toBeVisible({ timeout: 90_000 });

      const bubble = lostStoryBubble(page);
      await expect(bubble).toHaveCount(1);
      await bubble.scrollIntoViewIfNeeded();
      const notice = bubble.getByRole("group", { name: copy.neutral, exact: true });
      await expect(notice).toBeVisible();
      await expect(notice).toHaveAttribute("data-format", "file");
      await expect(notice).toContainText(copy.neutral);
      await expect(notice).toContainText(copy.missing);
      // Ni el tipo que manda la API para la 1.3.1 ni un tipo inventado: no se sabe si era foto o vídeo.
      await expect(bubble.getByRole("group", { name: copy.document, exact: true })).toHaveCount(0);
      // Sin reproductor, sin imagen y sin enlace al archivo.
      await expect(bubble.locator("img:not([data-slot='contact-avatar']), video, audio, canvas")).toHaveCount(0);
      await expect(bubble.locator("a[href*='/inbox/media/']")).toHaveCount(0);
      // La tarjeta de la historia y lo que dijo el cliente siguen.
      await expect(bubble.getByRole("group", { name: copy.story, exact: true })).toBeVisible();
      await expect(bubble.getByText("¡qué lindo!")).toBeVisible();

      // La historia de al lado, con copia, sí se pidió (la carga perezosa ya pasó por aquí)…
      await expect.poll(async () => (await mediaHits(page)).some((h) => h.id === STORY)).toBe(true);
      // …y la que no tiene copia, no: ni el navegador ni la API.
      expect(lostRequests).toEqual([]);
      expect((await mediaHits(page)).filter((h) => h.id === STORY_LOST)).toEqual([]);
    });
  }
});

/** Ancho y alto de cada ventana que se mira. 640 × 400 es 1280 × 800 al 200 %. */
// 768 px no está: ahí la columna de la conversación mide ~116 px (menú 256 + lista 320) y ya se
// salían la cabecera y la línea de la hora antes de la spec 103. Es la maqueta de la Bandeja
// (abierto desde la 082), no un formato: se mide cuando se arregle.
const SIZES: ReadonlyArray<readonly [number, number]> = [[640, 400], [414, 896], [1024, 768], [1280, 800], [1440, 900]];

test.describe("Puertas de interfaz (T021)", () => {
  for (const colorScheme of ["light", "dark"] as const) {
    test(`axe, 360 y 1920 px, 200 %, textos +30 %, áreas táctiles y contraste (${colorScheme})`, async ({ page }) => {
      await page.emulateMedia({ colorScheme });
      await page.route(POST_IMAGE, (route) => route.fulfill({ status: 200, contentType: "image/png", body: PIXEL }));
      // axe wcag2a/aa/21/22aa, 360 y 1920 px y +30 % de texto (`auditView` muta el texto: va primero y se recarga).
      await auditView(page, INBOX, async () => {
        await expect(page.getByRole("group", { name: "Ubicación" }).first()).toBeVisible({ timeout: 90_000 });
        await expect(page.getByText("Nuevo horario de sábados")).toBeVisible();
        // El aviso de la historia sin copia (D8) está cuando axe mira y el texto crece.
        await expect(page.locator("[data-format='file']")).toHaveCount(1);
      });

      await openThread(page);
      expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBe(colorScheme);
      const log = page.getByRole("log", { name: "Mensajes" });

      // Al 200 % y en otros anchos, nada se sale.
      for (const [width, height] of SIZES) {
        await page.setViewportSize({ width, height });
        await page.waitForTimeout(150);
        // Nada de lo de dentro del hilo se sale del hilo, en ningún ancho.
        const outOfLog = await log.evaluate((el) => {
          const edge = el.getBoundingClientRect().right;
          return Array.from(el.querySelectorAll<HTMLElement>("*"))
            .filter((n) => n.getBoundingClientRect().width > 0 && n.getBoundingClientRect().right > edge + 1)
            .map((n) => `${n.tagName.toLowerCase()}.${String(n.className).split(" ").slice(0, 3).join(".")}`);
        });
        expect(outOfLog, `a ${width} px algo se sale del hilo`).toEqual([]);
        expect(await overflowOffenders(page), `a ${width} px se desborda`).toEqual([]);
      }
      await page.setViewportSize({ width: 1280, height: 800 });

      // El anillo de foco de cada enlace nuevo, con teclado: 2 px o más (2.4.7, 2.4.13).
      await page.keyboard.press("Tab");
      for (const link of [
        log.getByRole("link", { name: /Abrir en el mapa/ }).first(),
        log.getByRole("link", { name: "Abrir presupuesto-de-la-boda-de-maria.pdf" }),
        log.getByRole("link", { name: "foto.png" }),
      ]) {
        await link.focus();
        const ring = await link.evaluate((el) => {
          const cs = getComputedStyle(el);
          return { visible: el.matches(":focus-visible"), width: Number.parseFloat(cs.outlineWidth), style: cs.outlineStyle };
        });
        expect(ring.visible).toBe(true);
        expect(ring.style).not.toBe("none");
        expect(ring.width).toBeGreaterThanOrEqual(2);
      }

      // Áreas táctiles de 24 × 24 o más (WCAG 2.5.8), medidas en pantalla.
      const small = await log.locator("[data-format] a, [data-format] button, a[data-format], audio, video").evaluateAll((els) =>
        els
          .map((el) => ({ el, r: el.getBoundingClientRect() }))
          .filter(({ r }) => r.width > 0 && (r.width < 24 || r.height < 24))
          .map(({ el, r }) => `${el.tagName} «${el.textContent?.trim().slice(0, 30)}» ${Math.round(r.width)}×${Math.round(r.height)}`),
      );
      expect(small).toEqual([]);

      // Contraste de lo nuevo, medido sobre lo pintado (axe ya lo mira; esto dice cuánto).
      const pairs = await log
        .locator("[data-format], [data-slot='no-reply'], [data-slot='quote'], [data-slot='message-change'], [aria-label='Reacciones'] li")
        .evaluateAll((els) => {
          // Chrome da los colores en `lab()`/`oklch()`, a veces translúcidos (`bg-primary/15`):
          // un lienzo los pasa a sRGB y se componen sobre lo que hay debajo antes de medir.
          const ctx = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
          const rgba = (css: string): [number, number, number, number] => {
            ctx.clearRect(0, 0, 1, 1);
            ctx.fillStyle = "transparent";
            ctx.fillStyle = css;
            ctx.fillRect(0, 0, 1, 1);
            const [r = 0, g = 0, b = 0, a = 0] = ctx.getImageData(0, 0, 1, 1).data;
            return [r, g, b, a / 255];
          };
          const mix = (top: number[], bottom: number[]) => [0, 1, 2].map((i) => top[i]! * top[3]! + bottom[i]! * (1 - top[3]!));
          const bgOf = (el: Element): number[] => {
            const layers: number[][] = [];
            for (let n: Element | null = el; n; n = n.parentElement) {
              const c = rgba(getComputedStyle(n).backgroundColor);
              if (c[3] > 0) layers.push(c);
              if (c[3] >= 0.999) break;
            }
            let base = [255, 255, 255];
            if (layers.length && layers[layers.length - 1]![3]! >= 0.999) base = layers.pop()!.slice(0, 3);
            for (let i = layers.length - 1; i >= 0; i--) base = mix(layers[i]!, base);
            return base;
          };
          const hex = (rgb: number[]) => `#${rgb.map((v) => Math.round(v).toString(16).padStart(2, "0")).join("")}`;
          const out: Array<{ text: string; fg: string; bg: string }> = [];
          for (const root of els) {
            const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
            while (walker.nextNode()) {
              const node = walker.currentNode as Text;
              const host = node.parentElement!;
              if (!node.textContent?.trim() || host.closest(".sr-only, audio, video")) continue;
              const bg = bgOf(host);
              out.push({ text: node.textContent.trim().slice(0, 30), fg: hex(mix(rgba(getComputedStyle(host).color), bg)), bg: hex(bg) });
            }
          }
          return out;
        });
      expect(pairs.length).toBeGreaterThan(20);
      expect(pairs.some((p) => p.text === "Archivo"), "no se midió el aviso de la historia sin copia").toBe(true);
      for (const p of pairs) {
        const fg = parseColor(p.fg);
        const bg = parseColor(p.bg);
        expect(fg && bg, `color sin leer: ${p.fg} sobre ${p.bg}`).toBeTruthy();
        expect(ratioOn(fg!, bg!), `«${p.text}»: ${p.fg} sobre ${p.bg}`).toBeGreaterThanOrEqual(4.5);
      }
    });
  }

  test("el tema oscuro pinta otra cosa que el claro (la pasada oscura no audita el claro)", async ({ page }) => {
    const surfaceOf = async () =>
      page.getByRole("group", { name: "Ubicación" }).first().evaluate((el) => getComputedStyle(el).backgroundColor);
    await page.emulateMedia({ colorScheme: "light" });
    await openThread(page);
    const light = await surfaceOf();
    await page.emulateMedia({ colorScheme: "dark" });
    await expect.poll(() => page.evaluate(() => document.documentElement.dataset.theme)).toBe("dark");
    await expect.poll(surfaceOf).not.toBe(light);
  });
});
