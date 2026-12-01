import { readFileSync } from "node:fs";
import { join } from "node:path";

import { formatHex, formatHex8, parse, toGamut, type Color } from "culori";

import { BANNER, emit } from "./_write.mts";

/**
 * Spec 031, D15: the app's colours are the console's, converted. The source
 * of truth is `packages/ui/src/styles/tokens.css` (OKLCH); this resolves every
 * `var()` the way the browser does on <html> — the @theme block, then the
 * light bridge (`:root`), then the dark one (`[data-theme="dark"]`) on top —
 * mixes `color-mix(... transparent)` into an alpha, maps to sRGB and writes hex.
 *
 * Only the roles the app uses leave this file: a component asks for
 * `colors.primaryText`, never for a brand swatch.
 */
const root = join(import.meta.dirname, "..");
const css = readFileSync(join(root, "../../packages/ui/src/styles/tokens.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

function block(selector: RegExp): Record<string, string> {
  const m = selector.exec(css);
  if (!m) throw new Error(`tokens.css: no block ${selector}`);
  let depth = 1;
  let i = m.index + m[0].length;
  const start = i;
  while (depth > 0 && i < css.length) {
    if (css[i] === "{") depth += 1;
    if (css[i] === "}") depth -= 1;
    i += 1;
  }
  const body = css.slice(start, i - 1);
  const vars: Record<string, string> = {};
  for (const decl of body.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) vars[decl[1]!] = decl[2]!.trim();
  return vars;
}

const theme = block(/@theme\s*\{/);
const light = { ...theme, ...block(/:root\s*\{/) };
const dark = { ...light, ...block(/\[data-theme="dark"\]\s*\{/) };

function resolve(value: string, vars: Record<string, string>, seen: string[] = []): string {
  return value.replace(/var\((--[\w-]+)(?:\s*,\s*([^)]+))?\)/g, (_all, name: string, fallback?: string) => {
    if (seen.includes(name)) throw new Error(`tokens.css: circular var ${[...seen, name].join(" → ")}`);
    const next = vars[name] ?? fallback;
    if (next === undefined) throw new Error(`tokens.css: ${name} is not defined`);
    return resolve(next, vars, [...seen, name]);
  });
}

const gamut = toGamut("rgb", "oklch");

function color(value: string): Color {
  const mix = /^color-mix\(in oklab,\s*(.+?)\s+(\d+(?:\.\d+)?)%,\s*transparent\)$/.exec(value);
  if (mix) {
    const base = color(mix[1]!);
    return { ...base, alpha: (base.alpha ?? 1) * (Number(mix[2]) / 100) };
  }
  const parsed = parse(value);
  if (!parsed) throw new Error(`tokens.css: cannot parse colour «${value}»`);
  return parsed;
}

function hex(value: string): string {
  const c = gamut(color(value));
  const alpha = c.alpha ?? 1;
  return (alpha < 1 ? formatHex8(c) : formatHex(c)).toUpperCase();
}

/** App role → the CSS variable it reads. Same names as the console's Tailwind roles. */
const ROLES = {
  background: "--background",
  foreground: "--foreground",
  card: "--card",
  cardForeground: "--card-foreground",
  primary: "--primary",
  primaryForeground: "--primary-foreground",
  primaryText: "--color-primary-text",
  primaryDeep: "--color-primary-deep",
  secondary: "--secondary",
  muted: "--muted",
  mutedForeground: "--muted-foreground",
  subtle: "--color-fg-subtle",
  accent: "--accent",
  accentForeground: "--accent-foreground",
  accentSoft: "--color-accent-soft",
  accentDeep: "--color-accent-deep",
  destructive: "--destructive",
  warning: "--warning",
  border: "--border",
  borderSoft: "--color-border-soft",
  input: "--input",
  ring: "--ring",
  scrim: "--color-scrim",
  positive: "--color-status-positive",
  positiveText: "--color-status-positive-text",
  positiveBg: "--color-status-positive-bg",
  warningSolid: "--color-status-warning",
  warningText: "--color-status-warning-text",
  warningBg: "--color-status-warning-bg",
  danger: "--color-status-danger",
  dangerText: "--color-status-danger-text",
  dangerBg: "--color-status-danger-bg",
  info: "--color-status-info",
  infoText: "--color-status-info-text",
  infoBg: "--color-status-info-bg",
  /** The brand's dark green: the ground of the app icon (iOS and Android adaptive). */
  brandGround: "--color-dark-green",
} as const;

/**
 * Spec 069 (D2): roles only the app reads, for the design the owner approved
 * (selection in ink, the mint highlight, the agent's bubble, the inverted
 * toast). They are computed from the same CSS variables, so `tokens.css` and
 * the web stay as they are. `over(color, alpha, ground)` lays a colour at an
 * alpha over an opaque ground and gives the opaque result (the design's
 * `color-mix(hi 16%, surface)`), because a bubble must not let the thread show
 * through.
 */
type Expr = string | { over: string; alpha: number; ground: string };
const APP_ROLES: Record<string, { light: Expr; dark: Expr }> = {
  /** What is chosen (a chip, a segment): ink, with a check, never colour alone. */
  selection: { light: "var(--color-rich-black)", dark: "var(--color-anti-flash)" },
  onSelection: { light: "var(--color-anti-flash)", dark: "var(--color-ink-surface)" },
  /** What deserves attention (unread dot, «hoy», the calm card): the brand's mint. */
  highlight: { light: "var(--color-mountain-meadow)", dark: "var(--color-mountain-meadow)" },
  highlightSoft: {
    light: "color-mix(in oklab, var(--color-mountain-meadow) 16%, transparent)",
    dark: "color-mix(in oklab, var(--color-mountain-meadow) 16%, transparent)",
  },
  onHighlight: { light: "var(--color-dark-green)", dark: "var(--color-dark-green)" },
  /** Small text in the highlight's hue that still reads at 4.5:1 on the ground (basil, not the demo's #087F5C). */
  highlightInk: { light: "var(--color-basil)", dark: "var(--color-mountain-meadow)" },
  /**
   * The edge of a control (a chip, a free hour, a block, the chosen segment):
   * the ink at half, 3:1 or more on a card, the screen and a muted track (R3.5).
   * `border` stays for dividers and cards, which are not controls.
   */
  controlBorder: {
    light: "color-mix(in oklab, var(--foreground) 50%, transparent)",
    dark: "color-mix(in oklab, var(--foreground) 50%, transparent)",
  },
  /** The agent's bubble: the mint at 16 % over the card, made opaque. */
  bubbleAgent: {
    light: { over: "var(--color-mountain-meadow)", alpha: 0.16, ground: "var(--card)" },
    dark: { over: "var(--color-mountain-meadow)", alpha: 0.16, ground: "var(--card)" },
  },
  /**
   * Spec 087 (Requisito 9): the demo's floating bars and controls. `glassFill`
   * is what the capsule and the header's buttons are made of: translucent, so
   * the content shows through (no blur on Android, 069 R4.3), but dense enough
   * that their labels read over any row. `lens` marks the current tab;
   * `segTrack` and `segThumb` are the segmented control's track and its thumb.
   */
  glassFill: {
    light: "color-mix(in oklab, var(--card) 92%, transparent)",
    dark: "color-mix(in oklab, var(--secondary) 92%, transparent)",
  },
  // Owner, 2026-12-01: the current tab on a lighter ground than the mint — white on the light bar, a light veil on the dark one.
  lens: {
    light: "var(--card)",
    dark: "color-mix(in oklab, var(--foreground) 14%, transparent)",
  },
  segTrack: {
    light: "color-mix(in oklab, var(--foreground) 7%, transparent)",
    dark: "color-mix(in oklab, var(--foreground) 7%, transparent)",
  },
  segThumb: {
    light: "var(--card)",
    dark: { over: "var(--color-accent-soft)", alpha: 0.2, ground: "var(--card)" },
  },
  /**
   * Spec 087, R10.7: the tab bar as the owner's references draw it — almost
   * opaque, a light rim and a wide shadow, so it stands out from the ground
   * and from a button passing under it. The current tab is a pill of `segThumb`.
   */
  barFill: {
    light: "color-mix(in oklab, var(--secondary) 96%, transparent)",
    dark: "color-mix(in oklab, var(--secondary) 97%, transparent)",
  },
  barRim: {
    light: "var(--card)",
    dark: "color-mix(in oklab, var(--foreground) 16%, transparent)",
  },
  /** Spec 087, R10.6: a chosen chip as the demo draws it — a mint fill with its ink on it, no border (the demo's `--ap-sel`). */
  chipOn: {
    light: "var(--color-pistachio)",
    dark: { over: "var(--color-mountain-meadow)", alpha: 0.28, ground: "var(--card)" },
  },
  onChipOn: {
    light: "var(--color-pine)",
    dark: { over: "var(--color-mountain-meadow)", alpha: 0.55, ground: "var(--color-anti-flash)" },
  },
  /** Spec 087, R10.3: the demo's switch thumb, white in both themes (its track off stays `subtle`, 3:1 on a card). */
  toggleThumb: { light: "var(--color-white)", dark: "var(--color-white)" },
  /** The press ripple, drawn over the content (owner, 2026-12-01): a see-through veil, so a label stays legible under the finger. */
  ripple: {
    light: "color-mix(in oklab, var(--foreground) 12%, transparent)",
    dark: "color-mix(in oklab, var(--foreground) 16%, transparent)",
  },
  /** The soft shadow under what floats (the capsule, the header's buttons): dark in both themes, never a halo. */
  glassShadow: {
    light: "color-mix(in oklab, var(--color-dark-green) 34%, transparent)",
    dark: "color-mix(in oklab, var(--color-dark-green) 80%, transparent)",
  },
  /** The soft green aurora at the top of the screens (the demo's three radial lights). */
  auroraA: {
    light: "color-mix(in oklab, var(--color-mountain-meadow) 20%, transparent)",
    dark: "color-mix(in oklab, var(--color-mountain-meadow) 16%, transparent)",
  },
  auroraB: {
    light: "color-mix(in oklab, var(--color-accent-soft) 55%, transparent)",
    dark: "color-mix(in oklab, var(--color-bangladesh-green) 30%, transparent)",
  },
  auroraC: {
    light: "color-mix(in oklab, var(--color-caribbean-green) 10%, transparent)",
    dark: "color-mix(in oklab, var(--color-caribbean-green) 6%, transparent)",
  },
  /** The toast is the inverse of the screen: dark on a light screen, light on a dark one. */
  toastBg: { light: "var(--foreground)", dark: "var(--foreground)" },
  toastFg: { light: "var(--background)", dark: "var(--background)" },
  toastAccent: { light: "var(--color-mountain-meadow)", dark: "var(--color-bangladesh-green)" },
};

/**
 * The channels' own colours (the logos of WhatsApp, Instagram and Messenger),
 * lighter in dark so they keep their contrast. Brand marks, not theme roles:
 * they live here so no screen writes a hex.
 */
const GOOGLE = { googleRed: "#EA4335", googleBlue: "#4285F4", googleYellow: "#FBBC05", googleGreen: "#34A853" };
const BRAND = {
  light: { whatsapp: "#1FA855", instagram: "#D6336C", messenger: "#0A7CFF", onBrand: "#FFFFFF", ...GOOGLE },
  dark: { whatsapp: "#25D366", instagram: "#F06595", messenger: "#4DA3FF", onBrand: "#FFFFFF", ...GOOGLE },
} as const;

function overHex(fg: string, alpha: number, ground: string): string {
  const a = gamut(color(fg));
  const b = gamut(color(ground));
  const mix = (x: number | undefined, y: number | undefined) => (x ?? 0) * alpha + (y ?? 0) * (1 - alpha);
  return formatHex({ mode: "rgb", r: mix(a.r, b.r), g: mix(a.g, b.g), b: mix(a.b, b.b) } as Color).toUpperCase();
}

function appPalette(vars: Record<string, string>, scheme: "light" | "dark"): Record<string, string> {
  return Object.fromEntries(
    Object.entries(APP_ROLES).map(([role, by]) => {
      const e = by[scheme];
      if (typeof e === "string") return [role, hex(resolve(e, vars))];
      return [role, overHex(resolve(e.over, vars), e.alpha, resolve(e.ground, vars))];
    }),
  );
}

function palette(vars: Record<string, string>): Record<string, string> {
  return Object.fromEntries(
    Object.entries(ROLES).map(([role, name]) => {
      const raw = vars[name];
      if (raw === undefined) throw new Error(`tokens.css: ${name} is not defined`);
      return [role, hex(resolve(raw, vars))];
    }),
  );
}

function px(name: string): number {
  const raw = theme[name];
  const m = raw ? /^(\d+(?:\.\d+)?)(px|ms)$/.exec(raw) : null;
  if (!m) throw new Error(`tokens.css: ${name} is not a px/ms value`);
  return Number(m[1]);
}

/**
 * The app's dark as the approved demo draws it (owner, 2026-12-01: «¿el modo
 * oscuro puede ser igual al de la demo?»): the demo's own dark values
 * (`docs/ux/auphere-customers/demo/src/css/10-app.css` `.vp.dk`, and the
 * owner's 19 Nov layer in `40-auphere.css`). Only the app's palette: the
 * shared `tokens.css` (and so the web console) is not touched.
 */
const DEMO_DARK: Record<string, string> = {
  foreground: "#E8F1EE", // --ap-ink
  cardForeground: "#E8F1EE",
  accentForeground: "#E8F1EE",
  mutedForeground: "#95A6A0", // --ap-muted, 6:1 on a card
  subtle: "#7F8F8A", // --ap-placeholder
  border: "#2B3732", // --ap-line
  secondary: "#222C28", // --ap-sunken
  muted: "#222C28",
  warning: "#F5B54A",
  warningText: "#F5B54A",
  warningBg: "#33260E",
  destructive: "#FF8A80",
  dangerText: "#FF8A80",
  dangerBg: "#3B1A17",
  positiveText: "#4ADE9B",
  positiveBg: "#12301F",
  // What is chosen is ink, white on the dark (19 Nov): chips, the chosen day.
  chipOn: "#EAF1EE",
  onChipOn: "#0F1A17",
  selection: "#EAF1EE",
  onSelection: "#0F1A17",
  // The tab's pill: a light veil (the demo's --gl-lens).
  lens: "#FFFFFF17",
  // The aurora, almost neutral (19 Nov): a breath of mint and a dark grey.
  auroraA: "#2CC2950F",
  auroraB: "#242E2A73",
  auroraC: "#00DF8100",
};

const out = {
  light: { ...palette(light), ...appPalette(light, "light") },
  dark: { ...palette(dark), ...appPalette(dark, "dark"), ...DEMO_DARK },
  brand: BRAND,
  radius: { sm: px("--radius-sm"), md: px("--radius-md"), full: px("--radius-full") },
  text: {
    xs: px("--text-xs"),
    sm: px("--text-sm"),
    base: px("--text-base"),
    md: px("--text-md"),
    lg: px("--text-lg"),
    xl: px("--text-xl"),
    "2xl": px("--text-2xl"),
  },
  duration: {
    instant: px("--duration-instant"),
    exit: px("--duration-exit"),
    fast: px("--duration-fast"),
    enter: px("--duration-enter"),
    state: px("--duration-state"),
  },
};

emit(
  join(root, "src/theme/tokens.gen.ts"),
  `${BANNER}// Source: packages/ui/src/styles/tokens.css · generator: scripts/gen-tokens.ts\n\n` +
    `export const tokens = ${JSON.stringify(out, null, 2)} as const;\n\n` +
    `export type Palette = { readonly [K in keyof typeof tokens.light]: string };\n`,
);
