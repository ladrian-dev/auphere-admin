/**
 * Spec 087 (3.5–3.8): the screenshot editor's state, with no canvas in it.
 *
 * Five tools: arrow, box, text, cover and crop. Every mark can be placed,
 * moved and removed with the keyboard alone (WCAG 2.5.7): a letter picks the
 * tool, Enter drops the first corner where the cursor is, the arrows move the
 * cursor, a second Enter places the mark. With a mark selected the arrows move
 * it (1 px, 10 px with Shift) and Delete removes it.
 *
 * Coordinates are the image's own pixels. «Cover» is always an opaque, solid
 * rectangle: never a blur, which can be undone (research R1, Unredacter).
 */

export type Tool = "arrow" | "box" | "text" | "cover" | "crop";
export type MarkKind = Exclude<Tool, "crop">;

export type Mark = {
  id: string;
  kind: MarkKind;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  text?: string;
  /** Only on «cover»: drawn as a solid block in the image's own colour. */
  opaque?: true;
};

export type Point = { x: number; y: number };
export type Crop = { x: number; y: number; width: number; height: number };
type Snapshot = { marks: Mark[]; crop: Crop | null };

export type EditorState = {
  width: number;
  height: number;
  tool: Tool;
  cursor: { x: number; y: number };
  anchor: { x: number; y: number } | null;
  /** The text tool asks for its words here before the mark exists. */
  pendingText: { x: number; y: number } | null;
  marks: Mark[];
  selected: string | null;
  crop: Crop | null;
  history: Snapshot[];
};

export type EditorAction =
  | { type: "key"; key: string; shift: boolean }
  | { type: "tool"; tool: Tool }
  /** Pressed on the image at `from` and let go at `to`, with the current tool. */
  | { type: "pointer"; from: Point; to: Point }
  | { type: "text"; text: string }
  | { type: "select"; id: string | null }
  | { type: "move"; id: string; dx: number; dy: number }
  | { type: "remove" }
  | { type: "undo" };

export const TOOL_KEYS: Record<string, Tool> = { a: "arrow", r: "box", t: "text", o: "cover", c: "crop" };
export const TOOL_ORDER: Tool[] = ["arrow", "box", "text", "cover", "crop"];
export const KEY_OF: Record<Tool, string> = { arrow: "A", box: "R", text: "T", cover: "O", crop: "C" };

/** The keyboard cursor moves about 1/80 of the image (10 px on an 800 px
 *  image): on a full-screen capture a fixed 10 px is invisible. */
function cursorStep(s: EditorState, big: boolean): number {
  const step = Math.max(10, Math.round(s.width / 80));
  return big ? step * 5 : step;
}

let counter = 0;
const nextId = () => `m${Date.now().toString(36)}${(counter++).toString(36)}`;

export function initialState(size: { width: number; height: number }): EditorState {
  return {
    width: size.width,
    height: size.height,
    tool: "arrow",
    cursor: { x: Math.round(size.width / 2), y: Math.round(size.height / 2) },
    anchor: null,
    pendingText: null,
    marks: [],
    selected: null,
    crop: null,
    history: [],
  };
}

/** A pasted or uploaded image was not masked by the console (3.8). */
export function needsRedactReminder(source: "paste" | "file" | "capture"): boolean {
  return source !== "capture";
}

function clamp(v: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, v));
}

function snapshot(s: EditorState): EditorState {
  return { ...s, history: [...s.history, { marks: s.marks, crop: s.crop }].slice(-50) };
}

function place(s: EditorState, kind: Tool, x1: number, y1: number, x2: number, y2: number, text?: string): EditorState {
  const cx1 = clamp(x1, 0, s.width);
  const cy1 = clamp(y1, 0, s.height);
  const cx2 = clamp(x2, 0, s.width);
  const cy2 = clamp(y2, 0, s.height);
  if (kind === "crop") {
    const crop = { x: Math.min(cx1, cx2), y: Math.min(cy1, cy2), width: Math.abs(cx2 - cx1), height: Math.abs(cy2 - cy1) };
    if (crop.width < 4 || crop.height < 4) return { ...s, anchor: null };
    return { ...snapshot(s), crop, anchor: null };
  }
  if (kind === "text" && !(text ?? "").trim()) return { ...s, anchor: null, pendingText: null };
  const mark: Mark = { id: nextId(), kind, x1: cx1, y1: cy1, x2: cx2, y2: cy2 };
  if (kind === "text") mark.text = (text ?? "").trim().slice(0, 120);
  if (kind === "cover") mark.opaque = true;
  const next = snapshot(s);
  return { ...next, marks: [...next.marks, mark], selected: mark.id, anchor: null, pendingText: null };
}

function moveSelected(s: EditorState, dx: number, dy: number): EditorState {
  const mark = s.marks.find((m) => m.id === s.selected);
  if (!mark) return s;
  return reduce(s, { type: "move", id: mark.id, dx, dy });
}

export function reduce(s: EditorState, action: EditorAction): EditorState {
  switch (action.type) {
    case "tool":
      return { ...s, tool: action.tool, anchor: null, pendingText: null, selected: null };
    case "pointer":
      return onPointer(s, action.from, action.to);
    case "text":
      return s.pendingText ? place(s, "text", s.pendingText.x, s.pendingText.y, s.pendingText.x, s.pendingText.y, action.text) : s;
    case "select":
      return { ...s, selected: action.id, anchor: null };
    case "move": {
      const next = snapshot(s);
      return {
        ...next,
        marks: next.marks.map((m) =>
          m.id === action.id ? { ...m, x1: m.x1 + action.dx, y1: m.y1 + action.dy, x2: m.x2 + action.dx, y2: m.y2 + action.dy } : m,
        ),
      };
    }
    case "remove": {
      if (!s.selected) return s;
      const next = snapshot(s);
      return { ...next, marks: next.marks.filter((m) => m.id !== s.selected), selected: null };
    }
    case "undo": {
      const last = s.history[s.history.length - 1];
      if (!last) return s;
      return { ...s, marks: last.marks, crop: last.crop, history: s.history.slice(0, -1), selected: null, anchor: null };
    }
    case "key":
      return onKey(s, action.key, action.shift);
  }
}

/**
 * A press on the image. The text tool asks for its words where it was pressed;
 * the others need a drag, so a plain click (a few pixels of jitter included)
 * only lets go of the selection instead of leaving an invisible mark. The
 * keyboard cursor follows the pointer, so the keyboard picks up from there.
 */
function onPointer(s: EditorState, from: Point, to: Point): EditorState {
  const at = (p: Point): Point => ({ x: clamp(p.x, 0, s.width), y: clamp(p.y, 0, s.height) });
  const cursor = at(to);
  if (s.tool === "text") return { ...s, cursor, pendingText: at(from), selected: null, anchor: null };
  const jitter = Math.max(4, Math.round(s.width / 200));
  if (Math.abs(to.x - from.x) < jitter && Math.abs(to.y - from.y) < jitter) {
    return { ...s, cursor, selected: null, anchor: null };
  }
  return { ...place(s, s.tool, from.x, from.y, to.x, to.y), cursor };
}

function onKey(s: EditorState, key: string, shift: boolean): EditorState {
  const tool = TOOL_KEYS[key.toLowerCase()];
  if (tool) return reduce(s, { type: "tool", tool });
  const arrows: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
  const dir = arrows[key];
  if (dir) {
    if (s.selected && !s.anchor) {
      const step = shift ? 10 : 1;
      return moveSelected(s, dir[0] * step, dir[1] * step);
    }
    const step = cursorStep(s, shift);
    return {
      ...s,
      cursor: { x: clamp(s.cursor.x + dir[0] * step, 0, s.width), y: clamp(s.cursor.y + dir[1] * step, 0, s.height) },
    };
  }
  if (key === "Enter") {
    if (s.tool === "text") return { ...s, pendingText: { ...s.cursor }, selected: null };
    if (!s.anchor) return { ...s, anchor: { ...s.cursor }, selected: null };
    return place(s, s.tool, s.anchor.x, s.anchor.y, s.cursor.x, s.cursor.y);
  }
  if (key === "Delete" || key === "Backspace") return reduce(s, { type: "remove" });
  if (key === "Escape") return { ...s, anchor: null, pendingText: null, selected: null };
  return s;
}
