import { describe, expect, it } from "vitest";

import { initialState, needsRedactReminder, reduce, type EditorState } from "../annotation-model";

/**
 * Spec 087 (3.5–3.8): el modelo del editor, sin lienzo. Todo lo que se hace con
 * el ratón se puede hacer con el teclado (WCAG 2.5.7): una letra elige la
 * herramienta, dos Intro colocan la marca y las flechas la mueven.
 */
const base = (): EditorState => initialState({ width: 800, height: 600 });

function keys(state: EditorState, ...list: string[]): EditorState {
  return list.reduce((s, key) => reduce(s, { type: "key", key, shift: false }), state);
}

describe("spec 087 — el modelo del editor", () => {
  it("cada herramienta tiene su letra", () => {
    const tools = ["a", "r", "t", "o", "c"].map((k) => keys(base(), k).tool);
    expect(tools).toEqual(["arrow", "box", "text", "cover", "crop"]);
  });

  it("dos Intro colocan una marca donde está el cursor, que se mueve con las flechas", () => {
    let s = keys(base(), "r");
    const start = s.cursor;
    s = keys(s, "Enter", "ArrowRight", "ArrowRight", "ArrowDown", "Enter");
    expect(s.marks).toHaveLength(1);
    const [mark] = s.marks;
    expect(mark!.kind).toBe("box");
    expect(mark!.x1).toBe(start.x);
    expect(mark!.x2).toBe(start.x + 20);
    expect(mark!.y2).toBe(start.y + 10);
    expect(s.selected).toBe(mark!.id);
  });

  it("las flechas mueven la marca elegida, Mayús 10 px, Supr la quita y ⌘Z deshace", () => {
    let s = keys(base(), "r", "Enter", "ArrowRight", "Enter");
    const before = s.marks[0]!;
    s = reduce(s, { type: "key", key: "ArrowLeft", shift: true });
    expect(s.marks[0]!.x1).toBe(before.x1 - 10);
    s = keys(s, "Delete");
    expect(s.marks).toHaveLength(0);
    s = reduce(s, { type: "undo" });
    expect(s.marks).toHaveLength(1);
  });

  it("tapar es siempre un rectángulo opaco y sólido", () => {
    const s = keys(base(), "o", "Enter", "ArrowRight", "ArrowDown", "Enter");
    expect(s.marks[0]).toMatchObject({ kind: "cover", opaque: true });
  });

  it("el recorte limita el lienzo y nunca sale de la imagen", () => {
    let s = keys(base(), "c");
    s = reduce(s, { type: "pointer", from: { x: -50, y: 100 }, to: { x: 400, y: 900 } });
    expect(s.crop).toEqual({ x: 0, y: 100, width: 400, height: 500 });
    s = reduce(s, { type: "undo" });
    expect(s.crop).toBeNull();
  });

  it("el texto se pone donde se pulsó con su contenido, y vacío no deja marca", () => {
    let s = keys(base(), "t");
    s = reduce(s, { type: "pointer", from: { x: 10, y: 12 }, to: { x: 10, y: 12 } });
    expect(s.pendingText).toEqual({ x: 10, y: 12 });
    s = reduce(s, { type: "text", text: "No lee las fotos" });
    expect(s.marks[0]).toMatchObject({ kind: "text", text: "No lee las fotos", x1: 10, y1: 12 });
    s = reduce(s, { type: "pointer", from: { x: 10, y: 10 }, to: { x: 10, y: 10 } });
    s = reduce(s, { type: "text", text: "   " });
    expect(s.marks).toHaveLength(1);
  });

  it("con el ratón, un clic sin arrastrar no deja marca y suelta la elegida; arrastrar sí la deja", () => {
    let s = reduce(base(), { type: "pointer", from: { x: 100, y: 100 }, to: { x: 300, y: 200 } });
    expect(s.marks).toHaveLength(1);
    expect(s.selected).toBe(s.marks[0]!.id);
    s = reduce(s, { type: "pointer", from: { x: 50, y: 50 }, to: { x: 52, y: 51 } });
    expect(s.marks).toHaveLength(1);
    expect(s.selected).toBeNull();
    expect(s.cursor).toEqual({ x: 52, y: 51 });
  });

  it("recuerda tapar con una imagen pegada o subida, no con una capturada", () => {
    expect(needsRedactReminder("paste")).toBe(true);
    expect(needsRedactReminder("file")).toBe(true);
    expect(needsRedactReminder("capture")).toBe(false);
  });
});
