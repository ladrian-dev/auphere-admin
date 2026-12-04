"use client";

import * as React from "react";

import { parseTimeSaid, timeSaid, type ClockFormat, type ClockLanguage } from "../lib/clock";
import { cn } from "../lib/utils";
import { Button } from "./button";
import { Input } from "./input";
import { Label } from "./label";

/**
 * The words the field says on its own, in the language of `language` (like
 * `clock.ts`, the words are ours). `{example}` is a time in the business's
 * format.
 */
export type TimeFieldMessages = { ambiguous: string; invalid: string };

const MESSAGES: Record<ClockLanguage, TimeFieldMessages> = {
  es: { ambiguous: "¿Mañana o tarde?", invalid: "No es una hora. Escribe, por ejemplo, {example}." },
  en: { ambiguous: "Morning or afternoon?", invalid: "That isn't a time. Try, for example, {example}." },
};

type Problem = { kind: "ambiguous"; options: [string, string] } | { kind: "invalid" };

/** Same spaces as `parseTimeSaid`: the normal one and the ones ICU or a phone type. */
const SPACES = /[\t\n\v\f\r     ]+/g;
/** An hour written with digits only, maybe with minutes or a trailing «h» — no a. m./p. m., no «de la tarde». */
const BARE = /^([0-9]{1,2})(?::([0-9]{2}))?(?: ?h)?$/;
const MIDNIGHT_WORDS = new Set(["medianoche", "midnight", "24", "24h", "24 h", "24:00"]);

function normal(text: string): string {
  return text.normalize("NFC").toLowerCase().replace(SPACES, " ").trim();
}

export type TimeFieldResult = { value: string } | { problem: Problem };

/**
 * What a written time means for a field (contracts/clock.md, «Lo que decide el
 * `TimeField`»):
 *
 * - whatever `parseTimeSaid` reads, as «HH:MM»;
 * - an hour from 1 to 12 with digits only («3») asks morning or afternoon, in
 *   both clocks; in 12 h, also with minutes («3:00», «12:30»), because there
 *   «10:30» does not say which;
 * - with `allowEndOfDay`, «24:00», «medianoche» and a midnight said in words
 *   («12:00 a. m.», «12 de la noche») close the day at «24:00»; a bare «00:00»
 *   stays «00:00».
 */
export function readTimeField(text: string, { clock, allowEndOfDay = false }: { clock: ClockFormat; allowEndOfDay?: boolean }): TimeFieldResult {
  const s = normal(text);
  if (allowEndOfDay && MIDNIGHT_WORDS.has(s)) return { value: "24:00" };
  const bare = BARE.exec(s);
  if (bare) {
    const hour = Number(bare[1]);
    const withMinutes = bare[2] !== undefined || s.endsWith("h");
    if (hour >= 1 && hour <= 12 && (!withMinutes || clock === "12h")) {
      const base = bare[2] === undefined ? String(hour) : `${hour}:${bare[2]}`;
      const am = parseTimeSaid(`${base} am`);
      const pm = parseTimeSaid(`${base} pm`);
      // «12» on a close: its a. m. is the end of the day, not its start.
      if (am && pm) return { problem: { kind: "ambiguous", options: [allowEndOfDay && am === "00:00" ? "24:00" : am, pm] } };
      return { problem: { kind: "invalid" } };
    }
  }
  const parsed = parseTimeSaid(s);
  if (parsed === null) return { problem: { kind: "invalid" } };
  if (allowEndOfDay && parsed === "00:00" && !bare) return { value: "24:00" };
  return { value: parsed };
}

/** «15:00» → «3:00 p. m.» / «15:00»; «24:00» → «12:00 a. m.» / «24:00». Anything else, as it came. */
function shown(value: string, clock: ClockFormat, language: ClockLanguage): string {
  const m = /^([0-9]{2}):([0-9]{2})$/.exec(value);
  if (!m) return value;
  try {
    return timeSaid(Number(m[1]), Number(m[2]), { clock, language });
  } catch {
    return value;
  }
}

export type TimeFieldProps = Omit<React.ComponentProps<"input">, "value" | "defaultValue" | "onChange" | "type" | "children"> & {
  /** «HH:MM» (24 h), «24:00» with `allowEndOfDay`, or «» while there is none. */
  value: string;
  /** Called only with a time the field understood, when the person leaves it or presses Enter. */
  onValueChange: (value: string) => void;
  /** The business's format, as the API sends it (`clock`): the field never guesses it. Missing, 24 h. */
  clock: ClockFormat;
  /** The language of «a. m.»/«AM» and of the field's own words. */
  language: ClockLanguage;
  /** The close of a shift: «24:00», «medianoche» and «12:00 a. m.» end the day. */
  allowEndOfDay?: boolean;
  /** A real `<label>`. Leave it out only when the caller labels the input (`Field`, `FormLabel`, `aria-labelledby`). */
  label?: React.ReactNode;
  /** Keep the label for screen readers only (a row of shifts that already says the day). */
  hideLabel?: boolean;
  messages?: Partial<TimeFieldMessages>;
  /** Classes of the wrapper — its width, mostly. */
  className?: string;
  inputClassName?: string;
};

/**
 * A time written by hand (spec 091, T030; requisito 2.2). Accepts «3pm», «3 de
 * la tarde», «15:00» or «3:00 p. m.», keeps «HH:MM», and on leaving shows the
 * business's format. An hour that does not say morning or afternoon is asked,
 * with the two times as buttons, and is not saved until one is chosen. It
 * replaces `<input type="time">`, which follows the browser's clock instead of
 * the business's and cannot say «24:00».
 */
function TimeField({
  value,
  onValueChange,
  clock: clockProp,
  language,
  allowEndOfDay = false,
  label,
  hideLabel = false,
  messages,
  className,
  inputClassName,
  id: idProp,
  ref,
  placeholder,
  onBlur,
  onKeyDown,
  "aria-describedby": describedByProp,
  "aria-invalid": invalidProp,
  ...props
}: TimeFieldProps) {
  // A response without `clock` (an API from before 091) reads as it always did: 24 h.
  const clock: ClockFormat = clockProp === "12h" ? "12h" : "24h";
  const generated = React.useId();
  const id = idProp ?? `time-field-${generated}`;
  const questionId = `${id}-question`;
  const errorId = `${id}-error`;
  const words = { ...MESSAGES[language], ...messages };
  const example = timeSaid(15, 0, { clock, language });
  // What the person is typing; `null` shows the value in the business's format.
  const [draft, setDraft] = React.useState<string | null>(null);
  const [problem, setProblem] = React.useState<Problem | null>(null);
  const inputRef = React.useRef<HTMLInputElement | null>(null);
  // The caller's ref too (react-hook-form focuses the field with an error).
  const setRefs = React.useCallback(
    (node: HTMLInputElement | null) => {
      inputRef.current = node;
      if (typeof ref === "function") ref(node);
      else if (ref) ref.current = node;
    },
    [ref],
  );

  /** `true` if the draft became a value (or there was nothing to read). */
  function commit(): boolean {
    if (draft === null) return true;
    if (normal(draft) === "") {
      // Emptying the field does not delete the time: it comes back.
      setDraft(null);
      setProblem(null);
      return true;
    }
    const read = readTimeField(draft, { clock, allowEndOfDay });
    if ("problem" in read) {
      setProblem(read.problem);
      return false;
    }
    setProblem(null);
    setDraft(null);
    if (read.value !== value) onValueChange(read.value);
    return true;
  }

  function choose(option: string) {
    setProblem(null);
    setDraft(null);
    if (option !== value) onValueChange(option);
    inputRef.current?.focus();
  }

  const asking = problem?.kind === "ambiguous";
  const problemId = problem ? (asking ? questionId : errorId) : null;
  const describedBy = [describedByProp, problemId].filter(Boolean).join(" ") || undefined;
  const invalid = problem !== null || invalidProp === true || invalidProp === "true";

  return (
    <div data-slot="time-field" className={cn("flex min-w-0 flex-col gap-1", className)}>
      {label ? (
        <Label htmlFor={id} className={cn("min-w-0", hideLabel && "sr-only")}>
          {label}
        </Label>
      ) : null}
      <Input
        {...props}
        ref={setRefs}
        id={id}
        type="text"
        inputMode="text"
        autoComplete="off"
        spellCheck={false}
        placeholder={placeholder ?? example}
        value={draft ?? shown(value, clock, language)}
        aria-describedby={describedBy}
        aria-invalid={invalid || undefined}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={(e) => {
          commit();
          onBlur?.(e);
        }}
        onKeyDown={(e) => {
          onKeyDown?.(e);
          if (e.key !== "Enter" || e.defaultPrevented) return;
          // An hour still to resolve must not send the form with the old one.
          if (!commit()) e.preventDefault();
        }}
        className={cn("tabular-nums", inputClassName)}
      />
      {/* Always mounted, so that a screen reader hears the question when it appears
          (the buttons come after the input, once Tab has already moved on). */}
      <p id={questionId} role="status" className={asking ? "min-w-0 text-xs text-pretty text-muted-foreground" : "sr-only"}>
        {asking ? words.ambiguous : null}
      </p>
      {problem?.kind === "ambiguous" ? (
        <div role="group" aria-labelledby={questionId} className="flex min-w-0 flex-wrap items-center gap-2">
          {problem.options.map((option) => (
            <Button key={option} type="button" size="sm" variant="outline" className="tabular-nums" onClick={() => choose(option)}>
              {shown(option, clock, language)}
            </Button>
          ))}
        </div>
      ) : null}
      {problem?.kind === "invalid" ? (
        <p id={errorId} role="alert" className="text-xs text-pretty text-destructive">
          {words.invalid.replace("{example}", example)}
        </p>
      ) : null}
    </div>
  );
}

export { TimeField };
