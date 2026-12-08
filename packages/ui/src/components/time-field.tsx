"use client";

import * as React from "react";
import { Autocomplete } from "@base-ui/react/autocomplete";
import { CheckIcon, ChevronDownIcon } from "lucide-react";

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

const DAY = 24 * 60;

function hhmm(minutes: number): string {
  return `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
}

/** A time the list offers: the value in 24 h, the label in the business's format. */
export type TimeSuggestion = { value: string; label: string };

/**
 * The times the list offers (AU-4): one every `step` minutes of the day.
 *
 * - An opening goes from «00:00» to the last step before «24:00».
 * - A close (`allowEndOfDay`) goes from the first step to «24:00», so that
 *   «12:00 a. m.» appears once and means the end of the day.
 * - A saved `current` off the step keeps its place, so the list always shows
 *   what the field says.
 */
export function timeSuggestions(
  step: number,
  { clock, language, allowEndOfDay = false, current }: { clock: ClockFormat; language: ClockLanguage; allowEndOfDay?: boolean; current?: string },
): TimeSuggestion[] {
  if (!Number.isInteger(step) || step < 1 || step > DAY / 2) throw new RangeError(`step must be a whole number of minutes from 1 to 720, got ${step}`);
  const values: string[] = [];
  for (let m = allowEndOfDay ? step : 0; m <= (allowEndOfDay ? DAY : DAY - 1); m += step) values.push(hhmm(m));
  const misplaced = allowEndOfDay ? current === "00:00" : current === "24:00";
  if (current && /^[0-9]{2}:[0-9]{2}$/.test(current) && !misplaced && !values.includes(current)) {
    values.push(current);
    values.sort();
  }
  return values.map((value) => ({ value, label: shown(value, clock, language) }));
}

/**
 * Whether a time of the list fits what is being typed. The same reader as the
 * field decides: «3pm», «15» or «3 de la tarde» show their hour (both, when
 * the hour does not say morning or afternoon); a time still half written
 * («15:3», «3:3») matches by its digits, in 24 h and in 12 h.
 */
export function suggestionMatches(
  suggestion: TimeSuggestion,
  typed: string,
  { clock, allowEndOfDay = false }: { clock: ClockFormat; allowEndOfDay?: boolean },
): boolean {
  const q = normal(typed);
  if (q === "") return true;
  const read = readTimeField(q, { clock, allowEndOfDay });
  const hours = "value" in read ? [read.value] : read.problem.kind === "ambiguous" ? read.problem.options : [];
  if (hours.length > 0) return hours.some((h) => h.slice(0, 2) === suggestion.value.slice(0, 2));
  const digits = q.replace(/[^0-9]/g, "");
  if (digits === "") return false;
  const hour = Number(suggestion.value.slice(0, 2));
  const minutes = suggestion.value.slice(3);
  const twelve = hour % 12 === 0 ? 12 : hour % 12;
  return [suggestion.value.replace(":", ""), `${hour}${minutes}`, `${twelve}${minutes}`].some((k) => k.startsWith(digits));
}

/**
 * Centres the current time in the list when the list opens, scrolling the
 * list only: `scrollIntoView` would also move the page under it.
 */
function centreInList(node: HTMLElement | null) {
  const list = node?.closest<HTMLElement>("[data-slot=time-field-options]");
  if (!node || !list) return;
  list.scrollTop = node.offsetTop - list.clientHeight / 2 + node.offsetHeight / 2;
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
  /**
   * Minutes between the times the list offers (30 for opening hours, 15 for
   * Aforo's shifts). Required: each place says its own. Typing still accepts
   * any minute.
   */
  step: number;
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
 * The one way to pick a time in Auphere (spec 091, T030; AU-4, 2026-12-07).
 *
 * - Write it: «3pm», «3 de la tarde», «15:00» or «3:00 p. m.». The field
 *   keeps «HH:MM» and, on leaving, shows the business's format.
 * - Or choose it: the field is a combobox. Clicking it, its chevron or ↓
 *   opens the times of the day every `step` minutes, in the business's
 *   format, with the current one centred. Typing narrows the list to the
 *   hour being written.
 * - An hour that does not say morning or afternoon is asked, with the two
 *   times as buttons, and is not saved until one is chosen.
 *
 * It replaces `<input type="time">`, which follows the browser's clock instead
 * of the business's and cannot say «24:00», and the dropdowns of fixed times
 * that only allowed the list.
 */
function TimeField({
  value,
  onValueChange,
  clock: clockProp,
  language,
  allowEndOfDay = false,
  step,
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
  "aria-labelledby": labelledByProp,
  "aria-invalid": invalidProp,
  disabled,
  ...props
}: TimeFieldProps) {
  // A response without `clock` (an API from before 091) reads as it always did: 24 h.
  const clock: ClockFormat = clockProp === "12h" ? "12h" : "24h";
  const generated = React.useId();
  const id = idProp ?? `time-field-${generated}`;
  const labelId = `${id}-label`;
  const questionId = `${id}-question`;
  const errorId = `${id}-error`;
  const words = { ...MESSAGES[language], ...messages };
  const example = timeSaid(15, 0, { clock, language });
  // What the person is typing; `null` shows the value in the business's format.
  const [draft, setDraft] = React.useState<string | null>(null);
  const [problem, setProblem] = React.useState<Problem | null>(null);
  const inputRef = React.useRef<HTMLInputElement | null>(null);
  // The time the list has highlighted: Enter then chooses it, it does not read the draft.
  const highlighted = React.useRef<TimeSuggestion | undefined>(undefined);
  const suggestions = React.useMemo(
    () => timeSuggestions(step, { clock, language, allowEndOfDay, current: value }),
    [step, clock, language, allowEndOfDay, value],
  );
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
        <Label id={labelId} htmlFor={id} className={cn("min-w-0", hideLabel && "sr-only")}>
          {label}
        </Label>
      ) : null}
      <Autocomplete.Root
        items={suggestions}
        value={draft ?? shown(value, clock, language)}
        onValueChange={(text, details) => {
          if (details.reason === "item-press") {
            const picked = suggestions.find((s) => s.label === text);
            if (picked) choose(picked.value);
            return;
          }
          // Escape or clearing goes back to the saved time, as leaving an empty field does.
          if (details.reason === "escape-key" || details.reason === "input-clear") {
            setDraft(null);
            setProblem(null);
            return;
          }
          setDraft(text);
        }}
        // Untouched, the list shows the whole day; while typing, only the hour being written.
        filter={(item: TimeSuggestion, query: string) => draft === null || suggestionMatches(item, query, { clock, allowEndOfDay })}
        onItemHighlighted={(item) => {
          highlighted.current = item;
        }}
        onOpenChange={(open) => {
          if (!open) highlighted.current = undefined;
        }}
        openOnInputClick
        disabled={disabled}
      >
        <div className="relative min-w-0">
          <Autocomplete.Input
            {...props}
            render={<Input />}
            ref={setRefs}
            id={id}
            inputMode="text"
            autoComplete="off"
            spellCheck={false}
            placeholder={placeholder ?? example}
            // While the list is open, Base UI hides the rest of the page from
            // screen readers, our <label> included: `aria-labelledby` keeps the
            // name, as hidden content it points to still counts.
            aria-labelledby={labelledByProp ?? (label ? labelId : undefined)}
            aria-describedby={describedBy}
            aria-invalid={invalid || undefined}
            onBlur={(e) => {
              commit();
              onBlur?.(e);
            }}
            onKeyDown={(e) => {
              onKeyDown?.(e);
              if (e.key !== "Enter" || e.defaultPrevented || highlighted.current) return;
              // An hour still to resolve must not send the form with the old one.
              if (!commit()) e.preventDefault();
            }}
            className={cn("pr-8 tabular-nums", inputClassName)}
          />
          <Autocomplete.Trigger
            data-slot="time-field-trigger"
            // The input is already in the tab order and opens with ↓: a second
            // stop that does the same only lengthens the keyboard path.
            tabIndex={-1}
            aria-hidden="true"
            className="absolute inset-y-0 right-0 flex items-center rounded-md px-2 text-muted-foreground outline-none disabled:pointer-events-none disabled:opacity-50"
          >
            <ChevronDownIcon className="pointer-events-none size-4" />
          </Autocomplete.Trigger>
        </div>
        <Autocomplete.Portal>
          <Autocomplete.Positioner sideOffset={4} className="isolate z-50">
            <Autocomplete.Popup
              data-slot="time-field-list"
              // Same box as the Combobox's list. Nothing matching what is
              // typed hides it: the field still reads the text on leaving.
              className="relative w-(--anchor-width) min-w-36 origin-(--transform-origin) overflow-hidden rounded-md bg-popover text-popover-foreground shadow-md ring-1 ring-foreground/10 duration-100 data-empty:hidden data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0"
            >
              {/* The listbox itself scrolls, not the box around it: a scroll area
                  needs keyboard access (WCAG 2.1.1), and the listbox has it
                  through the input (↑/↓ and `aria-activedescendant`), which is
                  how assistive tech and axe recognise a combobox's popup. */}
              <Autocomplete.List
                data-slot="time-field-options"
                className="relative max-h-[min(16rem,var(--available-height))] scroll-py-1 overflow-y-auto p-1"
              >
                {(item: TimeSuggestion) => {
                  const current = item.value === value;
                  return (
                    <Autocomplete.Item
                      key={item.value}
                      value={item}
                      ref={current ? centreInList : undefined}
                      data-current={current || undefined}
                      // The highlighted one shows by more than colour (WCAG 2.4.7
                      // and 1.4.11), as in the Combobox.
                      className="relative flex w-full cursor-default items-center rounded-md py-1 pr-8 pl-2 text-sm tabular-nums outline-none select-none data-highlighted:bg-accent data-highlighted:text-accent-foreground data-highlighted:ring-2 data-highlighted:ring-ring data-highlighted:ring-inset"
                    >
                      <span className="truncate">{item.label}</span>
                      {current ? (
                        <span className="pointer-events-none absolute right-2 flex size-4 items-center justify-center">
                          <CheckIcon aria-hidden="true" className="size-4" />
                        </span>
                      ) : null}
                    </Autocomplete.Item>
                  );
                }}
              </Autocomplete.List>
            </Autocomplete.Popup>
          </Autocomplete.Positioner>
        </Autocomplete.Portal>
      </Autocomplete.Root>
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
