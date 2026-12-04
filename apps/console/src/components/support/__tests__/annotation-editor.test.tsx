import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LocaleProvider } from "@/i18n/client";

/**
 * jsdom has no canvas, so konva is replaced by a stage that remembers what was
 * drawn and lets the test fire its pointer events. The editor's own logic (the
 * React state, the handlers) is the real one.
 */
const fake = vi.hoisted(() => {
  type Handler = (e: { target: unknown }) => void;
  class Node {
    attrs: Record<string, unknown>;
    handlers = new Map<string, Handler>();
    constructor(attrs: Record<string, unknown> = {}) {
      this.attrs = attrs;
    }
    on(name: string, fn: Handler) {
      this.handlers.set(name, fn);
    }
    off(name: string) {
      this.handlers.delete(name);
    }
    name() {
      return String(this.attrs.name ?? "");
    }
    x() {
      return Number(this.attrs.x ?? 0);
    }
    y() {
      return Number(this.attrs.y ?? 0);
    }
  }
  class Layer extends Node {
    children: Node[] = [];
    add(child: Node) {
      this.children.push(child);
    }
    draw() {}
  }
  class Stage extends Node {
    layers: Layer[] = [];
    pointer: { x: number; y: number } | null = null;
    constructor(attrs: Record<string, unknown>) {
      super(attrs);
      stages.push(this);
    }
    add(layer: Layer) {
      this.layers.push(layer);
    }
    destroyChildren() {
      this.layers = [];
    }
    destroy() {}
    getPointerPosition() {
      return this.pointer;
    }
    shapes() {
      return this.layers.flatMap((l) => l.children);
    }
    /** Konva namespaces events: `pointerdown.place` answers `pointerdown`. */
    fire(event: string, target: unknown) {
      for (const [name, fn] of this.handlers) if (name.split(".")[0] === event) fn({ target });
    }
  }
  class Image extends Node {}
  class Rect extends Node {}
  class Circle extends Node {}
  class Arrow extends Node {}
  class Text extends Node {}
  const stages: Stage[] = [];
  return { stages, Stage, Layer, Image, Rect, Circle, Arrow, Text };
});
vi.mock("konva", () => ({
  default: { Stage: fake.Stage, Layer: fake.Layer, Image: fake.Image, Rect: fake.Rect, Circle: fake.Circle, Arrow: fake.Arrow, Text: fake.Text },
}));

const { AnnotationEditor } = await import("../annotation-editor");

/** The capture, 800 × 600: drawn at 700 px wide, so at 0.875. */
class LoadedImage {
  naturalWidth = 800;
  naturalHeight = 600;
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  set src(_value: string) {
    queueMicrotask(() => this.onload?.());
  }
}

async function openEditor() {
  render(
    <LocaleProvider locale="es">
      <AnnotationEditor open src="blob:captura" source="capture" onCancel={() => {}} onUse={() => {}} />
    </LocaleProvider>,
  );
  await screen.findByRole("dialog", { name: "Señala el problema" });
  await waitFor(() => expect(screen.getByRole("button", { name: "Usar esta captura" })).toBeEnabled());
  const stage = fake.stages.at(-1)!;
  const background = stage.shapes().find((s) => s.name() === "background");
  return { stage, background };
}

/** Press on the image at one point and let go at another (both on screen).
 *  In a browser the press reaches the canvas element as well as konva. */
function drag(stage: InstanceType<typeof fake.Stage>, target: unknown, from: { x: number; y: number }, to: { x: number; y: number }) {
  act(() => {
    fireEvent.pointerDown(screen.getByRole("application", { name: "Captura que estás editando" }));
    stage.pointer = from;
    stage.fire("pointerdown", target);
  });
  act(() => {
    stage.pointer = to;
    stage.fire("pointerup", target);
  });
}

const cursors = (stage: InstanceType<typeof fake.Stage>) => stage.shapes().filter((s) => s instanceof fake.Circle);

/**
 * Spec 087 (3.5–3.7), tras la prueba en staging del 2026-12-01: pulsar sobre la
 * captura tumbaba la consola entera, y el cursor de teclado salía siempre, como
 * un círculo rojo en medio de la imagen.
 */
describe("spec 087 — el editor de la captura con el ratón", () => {
  beforeEach(() => {
    fake.stages.length = 0;
    vi.stubGlobal("Image", LoadedImage);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("pulsar sobre la captura sin arrastrar no rompe nada ni deja una marca", async () => {
    const { stage, background } = await openEditor();
    drag(stage, background, { x: 100, y: 100 }, { x: 100, y: 100 });
    drag(stage, background, { x: 200, y: 150 }, { x: 201, y: 150 });
    expect(screen.getByRole("dialog", { name: "Señala el problema" })).toBeInTheDocument();
    expect(screen.getByText("0 marcas")).toBeInTheDocument();
  });

  it("arrastrar sobre la captura deja una marca, y otra después", async () => {
    const { stage, background } = await openEditor();
    drag(stage, background, { x: 100, y: 100 }, { x: 300, y: 200 });
    expect(screen.getByText("1 marca")).toBeInTheDocument();
    drag(stage, background, { x: 50, y: 50 }, { x: 150, y: 120 });
    expect(screen.getByText("2 marcas")).toBeInTheDocument();
    expect(stage.shapes().filter((s) => s instanceof fake.Arrow)).toHaveLength(2);
  });

  it("con el texto, pulsar pide las palabras donde se pulsó", async () => {
    const { stage, background } = await openEditor();
    fireEvent.click(screen.getByRole("button", { name: /^Texto/ }));
    drag(stage, background, { x: 70, y: 35 }, { x: 70, y: 35 });
    expect(screen.getByRole("textbox", { name: "Texto de la marca" })).toBeInTheDocument();
  });

  it("añadir un texto no envía el formulario del ticket en el que vive el editor", async () => {
    const outer = vi.fn((e: { preventDefault(): void }) => e.preventDefault());
    render(
      <LocaleProvider locale="es">
        <form onSubmit={outer}>
          <AnnotationEditor open src="blob:captura" source="capture" onCancel={() => {}} onUse={() => {}} />
        </form>
      </LocaleProvider>,
    );
    await waitFor(() => expect(screen.getByRole("button", { name: "Usar esta captura" })).toBeEnabled());
    const stage = fake.stages.at(-1)!;
    fireEvent.click(screen.getByRole("button", { name: /^Texto/ }));
    drag(stage, stage.shapes().find((s) => s.name() === "background"), { x: 70, y: 35 }, { x: 70, y: 35 });
    const input = screen.getByRole("textbox", { name: "Texto de la marca" });
    fireEvent.change(input, { target: { value: "Aquí falla" } });
    fireEvent.submit(input.closest("form")!);
    expect(screen.getByText("1 marca")).toBeInTheDocument();
    expect(outer).not.toHaveBeenCalled();
  });

  it("el cursor de teclado no se pinta hasta que se usa el teclado, y el ratón lo quita", async () => {
    const { stage, background } = await openEditor();
    expect(cursors(stage)).toHaveLength(0);
    const canvas = screen.getByRole("application", { name: "Captura que estás editando" });
    fireEvent.keyDown(canvas, { key: "ArrowRight" });
    expect(cursors(stage)).toHaveLength(1);
    drag(stage, background, { x: 100, y: 100 }, { x: 100, y: 100 });
    expect(cursors(stage)).toHaveLength(0);
  });
});
