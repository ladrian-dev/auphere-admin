"use client";

import { ArrowUpRight, Crop as CropIcon, Square, SquareDashed, Type, Undo2, Trash2 } from "lucide-react";
import * as React from "react";

import { Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, Input, cn } from "@nexus/ui";

import { useT } from "@/i18n/client";

import {
  KEY_OF,
  TOOL_ORDER,
  initialState,
  needsRedactReminder,
  reduce,
  type EditorAction,
  type EditorState,
  type Mark,
  type Point,
  type Tool,
} from "./annotation-model";

/** A token's value, for the canvas: the marker and the cover are painted with
 *  the design system's own colours, read when drawing. */
function token(name: string, fallback: string): string {
  try {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
  } catch {
    return fallback;
  }
}
/** The marker red lives only inside the image: the interface keeps its colours. */
const marker = () => token("--destructive", "red");
/** The redaction block: solid, opaque, never a blur. */
const cover = () => token("--foreground", "black");

const TOOL_ICON: Record<Tool, React.ComponentType<{ className?: string; "aria-hidden"?: boolean }>> = {
  arrow: ArrowUpRight,
  box: Square,
  text: Type,
  cover: SquareDashed,
  crop: CropIcon,
};

type KonvaModule = typeof import("konva").default;

/**
 * Spec 087 (3.5–3.8): «Señala el problema», 760 px. Konva draws (loaded with
 * `import()` only when the editor opens, research R1); `annotation-model`
 * decides. Everything works from the keyboard (WCAG 2.5.7). «Usar esta
 * captura» flattens the image in the browser: only the flattened image leaves.
 */
export function AnnotationEditor({
  open,
  src,
  source,
  onCancel,
  onUse,
}: {
  open: boolean;
  src: string | null;
  source: "paste" | "file" | "capture";
  onCancel: () => void;
  onUse: (flattened: Blob) => void;
}) {
  const t = useT();
  const [state, setState] = React.useState<EditorState | null>(null);
  const [saving, setSaving] = React.useState(false);
  const [failed, setFailed] = React.useState(false);
  const [textDraft, setTextDraft] = React.useState("");
  /** The keyboard cursor is drawn only while the canvas is used from the
   *  keyboard: with the mouse it was a red circle in the middle of the image. */
  const [keyboard, setKeyboard] = React.useState(false);
  const hostRef = React.useRef<HTMLDivElement>(null);
  const konvaRef = React.useRef<{ Konva: KonvaModule; stage: InstanceType<KonvaModule["Stage"]>; image: HTMLImageElement; scale: number } | null>(null);
  const dispatch = React.useCallback((action: EditorAction) => setState((s) => (s ? reduce(s, action) : s)), []);

  // Load the image and konva when the editor opens; destroy the stage when it closes.
  React.useEffect(() => {
    if (!open || !src) return;
    let alive = true;
    const image = new Image();
    image.onload = async () => {
      try {
        const Konva = (await import("konva")).default;
        if (!alive || !hostRef.current) return;
        const width = Math.min(hostRef.current.clientWidth || 700, 700);
        const scale = Math.min(1, width / image.naturalWidth);
        const stage = new Konva.Stage({
          container: hostRef.current,
          width: Math.round(image.naturalWidth * scale),
          height: Math.round(image.naturalHeight * scale),
        });
        konvaRef.current = { Konva, stage, image, scale };
        setFailed(false);
        setState(initialState({ width: image.naturalWidth, height: image.naturalHeight }));
      } catch {
        if (alive) setFailed(true);
      }
    };
    image.onerror = () => alive && setFailed(true);
    image.src = src;
    return () => {
      alive = false;
      konvaRef.current?.stage.destroy();
      konvaRef.current = null;
      setState(null);
    };
  }, [open, src]);

  // Redraw on every change: a handful of marks, no need for diffing.
  React.useEffect(() => {
    const k = konvaRef.current;
    if (!k || !state) return;
    draw(k, state, dispatch, { cursor: keyboard });
  }, [state, dispatch, keyboard]);

  // Pointer: drag to place a mark (the keyboard path is in `onKeyDown`).
  React.useEffect(() => {
    const k = konvaRef.current;
    if (!k || !state) return;
    let start: Point | null = null;
    const toImage = (): Point | null => {
      const p = k.stage.getPointerPosition();
      return p ? { x: Math.round(p.x / k.scale), y: Math.round(p.y / k.scale) } : null;
    };
    k.stage.on("pointerdown.place", (e) => {
      const target = e.target as unknown as { name(): string };
      if ((e.target as unknown) !== k.stage && target.name() !== "background") return;
      start = toImage();
    });
    k.stage.on("pointerup.place", () => {
      // Read and clear `start` here, never inside a state updater: React may run
      // the updater later, during render, when `start` is already null — that
      // threw and took the whole console down (staging, 2026-12-01).
      const from = start;
      start = null;
      const to = toImage();
      if (from && to) dispatch({ type: "pointer", from, to });
    });
    return () => {
      k.stage.off("pointerdown.place");
      k.stage.off("pointerup.place");
    };
    // Re-bind only when the stage exists.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state !== null]);

  function onKeyDown(event: React.KeyboardEvent) {
    if (!state) return;
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "z") {
      event.preventDefault();
      dispatch({ type: "undo" });
      return;
    }
    const handled = ["Enter", "Delete", "Backspace", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "a", "r", "t", "o", "c", "A", "R", "T", "O", "C"];
    if (!handled.includes(event.key)) return;
    event.preventDefault();
    setKeyboard(true);
    dispatch({ type: "key", key: event.key, shift: event.shiftKey });
  }

  /** Reached with Tab: show the cursor straight away, so the keys have a place. */
  function onFocus(event: React.FocusEvent<HTMLDivElement>) {
    try {
      if (event.currentTarget.matches(":focus-visible")) setKeyboard(true);
    } catch {
      // A browser without :focus-visible: the first key shows the cursor.
    }
  }

  async function use() {
    const k = konvaRef.current;
    if (!k || !state) return;
    setSaving(true);
    try {
      // If the stage goes away mid-save (the editor closed), never hang on it.
      const timeout = new Promise<never>((_, reject) => window.setTimeout(() => reject(new Error("timeout")), 8000));
      draw(k, { ...state, selected: null, anchor: null }, dispatch, { forExport: true });
      const area = state.crop ?? { x: 0, y: 0, width: state.width, height: state.height };
      const blob = (await Promise.race([
        k.stage.toBlob({
          x: area.x * k.scale,
          y: area.y * k.scale,
          width: area.width * k.scale,
          height: area.height * k.scale,
          pixelRatio: 1 / k.scale,
          mimeType: "image/png",
        }),
        timeout,
      ])) as Blob | null;
      if (!blob) throw new Error("empty");
      onUse(blob);
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  }

  const count = state?.marks.length ?? 0;
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onCancel()}>
      <DialogContent className="max-h-[calc(100svh-2rem)] overflow-y-auto sm:max-w-190">
        <DialogHeader>
          <DialogTitle>{t("support.editor.title")}</DialogTitle>
          <DialogDescription>{t("support.editor.description")}</DialogDescription>
        </DialogHeader>
        {needsRedactReminder(source) ? (
          <p role="note" className="rounded-md bg-muted px-3 py-2 text-xs text-pretty">
            {t("support.editor.redact")}
          </p>
        ) : null}
        <div role="toolbar" aria-label={t("support.editor.tools")} className="flex min-w-0 flex-wrap items-center gap-1">
          {TOOL_ORDER.map((tool) => {
            const Icon = TOOL_ICON[tool];
            const label = t(`support.editor.tool.${tool}`);
            return (
              <Button
                key={tool}
                type="button"
                variant={state?.tool === tool ? "default" : "outline"}
                size="sm"
                aria-pressed={state?.tool === tool}
                aria-label={t("support.editor.tool.key", { tool: label, key: KEY_OF[tool] })}
                onClick={() => dispatch({ type: "tool", tool })}
              >
                <Icon className="size-4" aria-hidden /> <span className="max-sm:sr-only">{label}</span>
                <kbd aria-hidden="true" className="text-xs text-muted-foreground">
                  {KEY_OF[tool]}
                </kbd>
              </Button>
            );
          })}
          <span className="flex-1" />
          <Button type="button" variant="ghost" size="icon-sm" aria-label={t("support.editor.undo")} onClick={() => dispatch({ type: "undo" })}>
            <Undo2 aria-hidden="true" />
          </Button>
          <Button type="button" variant="ghost" size="icon-sm" aria-label={t("support.editor.delete")} disabled={!state?.selected} onClick={() => dispatch({ type: "remove" })}>
            <Trash2 aria-hidden="true" />
          </Button>
        </div>
        <div
          ref={hostRef}
          role="application"
          tabIndex={0}
          aria-label={t("support.editor.canvas")}
          aria-describedby="support-editor-keys"
          onKeyDown={onKeyDown}
          onFocus={onFocus}
          onBlur={() => setKeyboard(false)}
          onPointerDown={() => setKeyboard(false)}
          className={cn("min-h-40 w-full overflow-hidden rounded-md border border-border bg-muted outline-none focus-visible:ring-2 focus-visible:ring-ring")}
        />
        {!state && !failed ? (
          <p role="status" className="text-xs text-muted-foreground">
            {t("ui.loading")}
          </p>
        ) : null}
        <p id="support-editor-keys" className="text-xs text-muted-foreground text-pretty">
          {t("support.editor.keyboard")}{" "}
          <span aria-live="polite">{t(count === 1 ? "support.editor.marks.one" : "support.editor.marks.other", { n: count })}</span>
        </p>
        {state?.pendingText ? (
          <form
            className="flex min-w-0 items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              // The editor lives inside «Nuevo ticket»'s form, and React carries
              // the submit through the portal: without this, adding a label sent
              // the ticket (or jumped to its empty title) with the editor open.
              e.stopPropagation();
              dispatch({ type: "text", text: textDraft });
              setTextDraft("");
              hostRef.current?.focus();
            }}
          >
            <label className="flex min-w-0 flex-1 flex-col gap-1 text-sm">
              {t("support.editor.text.label")}
              <Input autoFocus value={textDraft} maxLength={120} onChange={(e) => setTextDraft(e.target.value)} />
            </label>
            <Button type="submit" variant="outline">
              {t("support.editor.text.add")}
            </Button>
          </form>
        ) : null}
        {failed ? (
          <p role="alert" className="text-sm text-destructive">
            {t("support.new.images.capture.failed")}
          </p>
        ) : null}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onCancel}>
            {t("support.editor.discard")}
          </Button>
          <Button type="button" disabled={!state || saving} onClick={() => void use()}>
            {t(saving ? "support.editor.saving" : "support.editor.use")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function draw(
  k: { Konva: KonvaModule; stage: InstanceType<KonvaModule["Stage"]>; image: HTMLImageElement; scale: number },
  s: EditorState,
  dispatch: (a: EditorAction) => void,
  opts: { forExport?: boolean; cursor?: boolean } = {},
) {
  const { Konva, stage, image, scale } = k;
  stage.destroyChildren();
  const layer = new Konva.Layer();
  stage.add(layer);
  layer.add(new Konva.Image({ image, width: image.naturalWidth * scale, height: image.naturalHeight * scale, name: "background" }));
  for (const mark of s.marks) layer.add(shapeOf(Konva, mark, scale, mark.id === s.selected && !opts.forExport, dispatch));
  if (!opts.forExport) {
    if (s.crop) {
      layer.add(
        new Konva.Rect({
          x: s.crop.x * scale,
          y: s.crop.y * scale,
          width: s.crop.width * scale,
          height: s.crop.height * scale,
          stroke: marker(),
          dash: [6, 4],
          strokeWidth: 1,
          listening: false,
        }),
      );
    }
    if (s.anchor) {
      layer.add(new Konva.Circle({ x: s.anchor.x * scale, y: s.anchor.y * scale, radius: 4, fill: marker(), listening: false }));
    }
    if (opts.cursor) {
      layer.add(new Konva.Circle({ x: s.cursor.x * scale, y: s.cursor.y * scale, radius: 6, stroke: marker(), strokeWidth: 2, listening: false }));
    }
  }
  layer.draw();
}

function shapeOf(Konva: KonvaModule, m: Mark, scale: number, selected: boolean, dispatch: (a: EditorAction) => void) {
  const x = Math.min(m.x1, m.x2) * scale;
  const y = Math.min(m.y1, m.y2) * scale;
  const width = Math.abs(m.x2 - m.x1) * scale;
  const height = Math.abs(m.y2 - m.y1) * scale;
  const MARKER = marker();
  const common = {
    draggable: true,
    shadowColor: selected ? MARKER : undefined,
    shadowBlur: selected ? 8 : 0,
  };
  let shape: InstanceType<KonvaModule["Shape"]>;
  if (m.kind === "cover") {
    shape = new Konva.Rect({ x, y, width, height, fill: cover(), ...common, dash: selected ? [4, 3] : undefined, stroke: selected ? MARKER : undefined });
  } else if (m.kind === "box") {
    shape = new Konva.Rect({ x, y, width, height, stroke: MARKER, strokeWidth: 3, ...common });
  } else if (m.kind === "arrow") {
    shape = new Konva.Arrow({ points: [m.x1 * scale, m.y1 * scale, m.x2 * scale, m.y2 * scale], stroke: MARKER, fill: MARKER, strokeWidth: 3, pointerLength: 12, pointerWidth: 12, ...common });
  } else {
    shape = new Konva.Text({ x: m.x1 * scale, y: m.y1 * scale, text: m.text ?? "", fontSize: 18, fontStyle: "bold", fill: MARKER, ...common });
  }
  const start = { x: shape.x(), y: shape.y() };
  shape.on("pointerdown", (e) => {
    e.cancelBubble = true;
    dispatch({ type: "select", id: m.id });
  });
  shape.on("dragend", () => {
    dispatch({ type: "move", id: m.id, dx: Math.round((shape.x() - start.x) / scale), dy: Math.round((shape.y() - start.y) / scale) });
  });
  return shape;
}
