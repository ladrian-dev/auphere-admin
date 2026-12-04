import { ScrollView, StyleSheet, Switch, View } from "react-native";

import { ApiError } from "@/api/errors";
import { NOTICE_MINUTES, type Block, type ConfigPatch, type Notice, type NoticeSettings, type NoticesPatch, type ResConfig } from "@/api/reservas";
import type { Locale, T } from "@/i18n/t";
import { oneFullStop } from "@/lib/biz-clock";
import { timeOf, timeStyle, type TimeStyle } from "@/lib/reservas-model";
import { TOUCH, useTheme } from "@/theme/theme";
import { Button, IconButton } from "@/ui/button";
import { Chip } from "@/ui/chip";
import { Group, Row } from "@/ui/group";
import { icons } from "@/ui/icon";
import { Text } from "@/ui/text";
import { switchColors } from "@/ui/switch-colors";

import { calendarText, dayTitle, duration, price } from "./format";
import { FieldError } from "./form-field";

const STAYS = [60, 90, 120, 150];
const LEADS = [1, 2, 4, 24];
/**
 * Spec 091 (R5.1): the hours the first notice offers, inside the margins the
 * API gives (`min`, `max`; never copied here). A chip per hour of 12–72 would
 * be sixty-one; these are the ones a business picks, plus both ends and the
 * one stored (any other hour is set on the web and shown here as it is). The
 * second notice and the hours without notices offer every hour of theirs.
 */
const FIRST_HOURS = [12, 18, 24, 36, 48, 72];

/** A refusal said at its field (spec 091, contracts/reservas-settings.md: 422 with `field`). */
export type FieldErrorAt = { field: string; text: string };

/**
 * «Ajustes de reservas» (spec 044, Requisito 8): the mode (from the admin),
 * the business hours (from the profile; edited on the web), and what the API
 * lets this person change from the console customers — and therefore from
 * here (clarification 1): in Aforo the capacity, the table time, the maximum
 * per booking and the seats kept for walk-ins; the waitlist and its notice;
 * the confirmation; and the blocks. What it does not let change is read, with
 * where it changes, never a control that does nothing. In Servicios the team
 * (with its Google Calendar) and the services are read here and edited on the
 * web.
 */
export function ReservasSettings({
  config,
  online,
  saving,
  onPatch,
  onUnblock,
  onBlock,
  onWeb,
  fieldError = null,
  t,
  locale,
}: {
  config: ResConfig;
  online: boolean;
  saving: boolean;
  onPatch: (p: ConfigPatch) => void;
  onUnblock: (b: Block) => void;
  onBlock: () => void;
  /** «Editar en la web»: a button that does something, never a dead one (R17.3). */
  onWeb?: () => void;
  /** Spec 091: the last change the API refused, said under its control. */
  fieldError?: FieldErrorAt | null;
  t: T;
  locale: Locale;
}) {
  const { colors } = useTheme();
  // Spec 091 (R1.4): the business's format, the app's words.
  const style = timeStyle(config, locale);
  const cap = config.capacity;
  // Editable is the API's word and the network; saving only disables — the controls stay
  // mounted so the screen reader keeps its place (WCAG 2.4.3, gate review).
  const capEditable = !!cap?.editable && online;
  const waitEditable = config.waitlist.editable && online;
  const confEditable = config.confirmation.editable && online;
  const unit = cap?.unit ?? "";
  const notice = config.agent?.minNoticeMin ?? 60;
  // A notice stored by hand outside the list is shown as it is, until someone changes it (as the web).
  const notices = (NOTICE_MINUTES as readonly number[]).includes(notice) ? [...NOTICE_MINUTES] : [...NOTICE_MINUTES, notice].sort((a, b) => a - b);
  const noticeLabel = (m: number) =>
    m === 0 ? t("reservas.settings.notice.none") : m % 60 === 0 ? t("reservas.settings.notice.hours", { hours: m / 60 }) : t("reservas.settings.notice.minutes", { minutes: m });

  return (
    <View style={styles.stack}>
      <Group>
        <Row
          label={t("reservas.settings.mode")}
          value={t(config.mode === "capacity" ? "reservas.settings.mode.capacity" : "reservas.settings.mode.services")}
          hint={t("reservas.settings.mode.hint")}
        />
      </Group>

      {cap ? (
        <Group title={t("reservas.settings.capacity")}>
          <NumberRow
            label={t("reservas.settings.capacity.max")}
            value={cap.capacity}
            shown={`${cap.capacity} ${unit}`}
            step={2}
            min={10}
            editable={capEditable} busy={saving}
            onChange={(v) => onPatch({ capacity: { capacity: v } })}
            t={t}
          />
          <View style={styles.block}>
            <Text variant="body">{t("reservas.settings.capacity.stay")}</Text>
            {capEditable ? (
              <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chips} accessibilityRole="radiogroup">
                {STAYS.map((m) => (
                  <Chip key={m} label={duration(m, t)} on={cap.stayMin === m} disabled={saving} onPress={() => onPatch({ capacity: { stayMin: m } })} />
                ))}
              </ScrollView>
            ) : (
              <Text variant="bodyStrong">{duration(cap.stayMin, t)}</Text>
            )}
          </View>
          <NumberRow label={t("reservas.settings.capacity.maxParty")} value={cap.maxParty} shown={`${cap.maxParty} ${unit}`} step={1} min={1} editable={capEditable} busy={saving} onChange={(v) => onPatch({ capacity: { maxParty: v } })} t={t} />
          <NumberRow
            label={t("reservas.settings.capacity.walkin")}
            hint={t("reservas.settings.capacity.walkin.hint")}
            value={cap.walkinReserved}
            shown={`${cap.walkinReserved} ${unit}`}
            step={1}
            min={0}
            editable={capEditable} busy={saving}
            onChange={(v) => onPatch({ capacity: { walkinReserved: v } })}
            t={t}
          />
          {!cap.editable ? <Row label={t("reservas.settings.readOnly")} tone="mutedForeground" /> : null}
        </Group>
      ) : null}

      <Group title={t("reservas.settings.hours")}>
        {hourRuns(config, style, t).map((run) =>
          // Aforo's shifts are long: under the days, not squeezed beside them (first iOS pass).
          cap && run.text !== t("reservas.settings.closed") ? (
            <Row key={run.from} label={run.days} hint={run.text} />
          ) : (
            <Row key={run.from} label={run.days} value={run.text} />
          ),
        )}
        <Row label={t("reservas.settings.hours.hint")} tone="mutedForeground" />
      </Group>

      {config.services ? (
        <>
          <Group title={t("reservas.settings.team")}>
            {config.services.team.map((p) => (
              <Row key={p.id} label={p.name} hint={calendarText(p, t)} />
            ))}
          </Group>
          <Group title={t("reservas.settings.services")}>
            {config.services.catalog.map((s) => (
              <Row key={s.id} label={s.name} value={s.price === null ? duration(s.durationMin, t) : `${duration(s.durationMin, t)} · ${price(s.price, config.currency, locale)}`} />
            ))}
            <Row label={t("reservas.settings.readOnly")} tone="mutedForeground" />
          </Group>
        </>
      ) : null}

      {/* Spec 069 (R17.3): what only the web edits, said once, with the way there. */}
      <View style={styles.stackSmall}>
        <Text variant="footnote" tone="mutedForeground" style={styles.note}>
          {t("reservas.settings.web")}
        </Text>
        {onWeb ? (
          <Group>
            <Row kind="external" label={t("reservas.settings.web.open")} hint={t("reservas.settings.web.hint")} onPress={onWeb} />
          </Group>
        ) : null}
      </View>

      {/* Spec 064 R1, 069 R17.1: how soon the agent may give a time. */}
      <Group title={t(config.mode === "capacity" ? "reservas.settings.agent.capacity" : "reservas.settings.agent.services")}>
        <View style={styles.block}>
          <Text variant="body">{t("reservas.settings.notice")}</Text>
          {online ? (
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chips} accessibilityRole="radiogroup" accessibilityLabel={t("reservas.settings.notice")}>
              {notices.map((m) => (
                // The waitlist's lead has «1 h» chips too: each says which it is (WCAG 2.4.6).
                <Chip
                  key={m}
                  label={noticeLabel(m)}
                  accessibilityLabel={`${t("reservas.settings.notice")}: ${noticeLabel(m)}`}
                  on={notice === m}
                  disabled={saving}
                  onPress={() => onPatch({ agent: { minNoticeMin: m } })}
                />
              ))}
            </ScrollView>
          ) : (
            <Text variant="bodyStrong">{noticeLabel(notice)}</Text>
          )}
          <Text variant="footnote" tone="mutedForeground">
            {t("reservas.settings.notice.hint")}
          </Text>
        </View>
      </Group>

      <Group title={t("reservas.settings.reminders")}>
        <SwitchRow
          label={t("reservas.settings.reminder")}
          hint={t("reservas.settings.reminder.hint")}
          value={config.reminders ?? true}
          editable={online}
          busy={saving}
          onChange={(v) => onPatch({ reminders: v })}
          t={t}
        />
        {config.notices
          ? noticeRows({
              notices: config.notices,
              silent: config.reminders === false && !config.confirmation.enabled,
              editable: online,
              busy: saving,
              onPatch: (n) => onPatch({ notices: n }),
              error: fieldError,
              style,
              t,
            })
          : null}
        {fieldError && placeOf(fieldError.field) === "group" ? (
          <View style={styles.errorRow}>
            <FieldError text={fieldError.text} />
          </View>
        ) : null}
      </Group>

      <Group title={t("reservas.settings.waitlist")}>
        <SwitchRow
          label={t("reservas.settings.waitlist.toggle")}
          value={config.waitlist.enabled}
          editable={waitEditable}
          busy={saving}
          onChange={(v) => onPatch({ waitlist: { enabled: v } })}
          t={t}
        />
        <View style={styles.block}>
          <Text variant="body">{t("reservas.settings.waitlist.lead")}</Text>
          {waitEditable ? (
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chips} accessibilityRole="radiogroup">
              {LEADS.map((h) => (
                <Chip key={h} label={t("reservas.settings.hoursN", { h })} on={config.waitlist.leadHours === h} disabled={saving} onPress={() => onPatch({ waitlist: { leadHours: h } })} />
              ))}
            </ScrollView>
          ) : (
            <Text variant="bodyStrong">{t("reservas.settings.hoursN", { h: config.waitlist.leadHours })}</Text>
          )}
          <Text variant="footnote" tone="mutedForeground">
            {t("reservas.settings.waitlist.lead.hint")}
          </Text>
        </View>
        <SwitchRow
          label={t("reservas.settings.confirmation")}
          hint={confirmationHint(config, style, t)}
          value={config.confirmation.enabled}
          editable={confEditable}
          busy={saving}
          onChange={(v) => onPatch({ confirmation: { enabled: v } })}
          t={t}
        />
        {!config.waitlist.editable || !config.confirmation.editable ? <Row label={t("reservas.settings.readOnly")} tone="mutedForeground" /> : null}
      </Group>

      {cap ? (
        <View style={styles.stackSmall}>
          <Group title={t("reservas.settings.blocks")}>
            {cap.blocks.length === 0 ? (
              <Row label={t("reservas.settings.blocks.empty")} tone="mutedForeground" />
            ) : (
              cap.blocks.map((b) => (
                <View key={b.id} style={styles.blockRow}>
                  <View style={styles.flex}>
                    <Text variant="body">{`${dayTitle(b.date, locale)} · ${b.shift ?? `${timeOf(b.from, style)}–${timeOf(b.until, style)}`}`}</Text>
                    <Text variant="footnote" tone="mutedForeground">
                      {b.reason}
                    </Text>
                  </View>
                  {capEditable ? <Button label={t("reservas.settings.blocks.remove")} variant="ghost" compact onPress={() => onUnblock(b)} /> : null}
                </View>
              ))
            )}
          </Group>
          {online ? <Button label={t("reservas.menu.block")} variant="secondary" icon={icons.block} onPress={onBlock} /> : null}
        </View>
      ) : null}
      <View style={{ height: 8, backgroundColor: colors.background }} />
    </View>
  );
}

function NumberRow({
  label,
  hint,
  value,
  shown,
  step,
  min,
  editable,
  busy,
  onChange,
  t,
}: {
  label: string;
  hint?: string;
  value: number;
  shown: string;
  step: number;
  min: number;
  editable: boolean;
  busy: boolean;
  onChange: (v: number) => void;
  t: T;
}) {
  if (!editable) return <Row label={label} value={shown} hint={hint} />;
  return (
    <View style={styles.numberRow}>
      <View style={styles.flex}>
        <Text variant="body">{label}</Text>
        {hint ? (
          <Text variant="footnote" tone="mutedForeground">
            {hint}
          </Text>
        ) : null}
      </View>
      <IconButton icon={icons.minus} label={`${label}: ${t("reservas.stepper.minus").toLocaleLowerCase()}`} disabled={busy || value - step < min} onPress={() => onChange(value - step)} />
      <Text variant="bodyStrong" style={styles.num} accessibilityLabel={`${label}: ${shown}`}>
        {String(value)}
      </Text>
      <IconButton icon={icons.plus} label={`${label}: ${t("reservas.stepper.plus").toLocaleLowerCase()}`} disabled={busy} onPress={() => onChange(value + step)} />
    </View>
  );
}

function SwitchRow({ label, hint, value, editable, busy, onChange, t }: { label: string; hint?: string; value: boolean; editable: boolean; busy: boolean; onChange: (v: boolean) => void; t: T }) {
  const { colors } = useTheme();
  if (!editable) return <Row label={label} value={t(value ? "reservas.settings.yes" : "reservas.settings.no")} hint={hint} />;
  return (
    <View style={styles.numberRow}>
      <View style={styles.flex}>
        <Text variant="body">{label}</Text>
        {hint ? (
          <Text variant="footnote" tone="mutedForeground">
            {hint}
          </Text>
        ) : null}
      </View>
      <Switch
        accessibilityLabel={label}
        value={value}
        disabled={busy}
        onValueChange={onChange}
        {...switchColors(colors)}
      />
    </View>
  );
}

/**
 * The confirmation's hint. With the notices (Servicios, spec 091 R5.2) they say
 * when; without them (Aforo) its own choice says it, its hour in the
 * business's format.
 */
function confirmationHint(config: ResConfig, style: TimeStyle, t: T): string {
  if (config.notices) return t("reservas.settings.confirmation.notices");
  const when = config.confirmation.when;
  return when === "same_day_12" ? oneFullStop(t("reservas.settings.confirmation.same_day_12", { time: timeOf(12 * 60, style) })) : t(`reservas.settings.confirmation.${when}`);
}

type Place = "first" | "second" | "from" | "until" | "group";

/** Where a refused field is said: under the control that changes it, or at the end of the group. */
function placeOf(field: string): Place {
  if (field.startsWith("notices.first")) return "first";
  if (field.startsWith("notices.second")) return "second";
  if (field === "notices.quiet.from") return "from";
  if (field === "notices.quiet.until") return "until";
  return "group";
}

/** The hours a list offers: those inside the margins, both ends, and the one stored (shown as it is, as the web does). */
function hoursOffered(min: number, max: number, current: number, presets?: readonly number[]): number[] {
  const inside = presets ?? Array.from({ length: Math.max(0, max - min + 1) }, (_, i) => min + i);
  return [...new Set([min, max, current, ...inside.filter((h) => h >= min && h <= max)])].filter((h) => Number.isInteger(h)).sort((a, b) => a - b);
}

/**
 * Spec 091 (R5.1, R5.2, R5.6): the two notices of Servicios — each its switch
 * and, while on, its hours — and the hours without notices, «Desde» and
 * «Hasta», which do not switch off. Each a row of the «Recordatorios» group.
 * What a refusal says goes under the control it is about.
 */
function noticeRows({
  notices,
  silent,
  editable,
  busy,
  onPatch,
  error,
  style,
  t,
}: {
  notices: NoticeSettings;
  /** «Pedir confirmación» and the reminder both off: no notice goes out (R5.2). */
  silent: boolean;
  editable: boolean;
  busy: boolean;
  onPatch: (n: NoticesPatch) => void;
  error: FieldErrorAt | null;
  style: TimeStyle;
  t: T;
}) {
  const at = (p: Place) => (error && placeOf(error.field) === p ? error.text : null);
  const q = notices.quiet;
  const time = (h: number) => timeOf(h * 60, style);
  return [
    <View key="about" style={styles.block}>
      <Text variant="footnote" tone="mutedForeground">
        {t(silent ? "reservas.settings.notices.none" : "reservas.settings.notices.hint")}
      </Text>
    </View>,
    <NoticeRow
      key="first"
      label={t("reservas.settings.notices.first")}
      notice={notices.first}
      presets={FIRST_HOURS}
      editable={editable}
      busy={busy}
      onPatch={(p) => onPatch({ first: p })}
      error={at("first")}
      t={t}
    />,
    <NoticeRow
      key="second"
      label={t("reservas.settings.notices.second")}
      notice={notices.second}
      editable={editable}
      busy={busy}
      onPatch={(p) => onPatch({ second: p })}
      error={at("second")}
      t={t}
    />,
    <View key="quiet" style={styles.block}>
      <Text variant="body">{t("reservas.settings.quiet")}</Text>
      {editable ? (
        <>
          <HourChips
            edge={t("reservas.settings.quiet.from")}
            hours={hoursOffered(q.fromMin, q.fromMax, q.from)}
            value={q.from}
            busy={busy}
            label={time}
            onPick={(h) => onPatch({ quiet: { from: h } })}
            t={t}
          />
          {at("from") ? <FieldError text={at("from")!} /> : null}
          <HourChips
            edge={t("reservas.settings.quiet.until")}
            hours={hoursOffered(q.untilMin, q.untilMax, q.until)}
            value={q.until}
            busy={busy}
            label={time}
            onPick={(h) => onPatch({ quiet: { until: h } })}
            t={t}
          />
          {at("until") ? <FieldError text={at("until")!} /> : null}
        </>
      ) : (
        <Text variant="bodyStrong">{t("reservas.settings.quiet.range", { from: time(q.from), until: time(q.until) })}</Text>
      )}
      <Text variant="footnote" tone="mutedForeground">
        {t("reservas.settings.quiet.hint")}
      </Text>
    </View>,
  ];
}

function NoticeRow({
  label,
  notice,
  presets,
  editable,
  busy,
  onPatch,
  error,
  t,
}: {
  label: string;
  notice: Notice;
  /** The hours offered inside the margins; without them, every hour. */
  presets?: readonly number[];
  editable: boolean;
  busy: boolean;
  onPatch: (p: { enabled?: boolean; hours?: number }) => void;
  error: string | null;
  t: T;
}) {
  const said = notice.enabled ? t("reservas.settings.notices.before", { h: notice.hours }) : t("reservas.settings.notices.off");
  return (
    <View>
      {editable ? (
        <SwitchRow label={label} value={notice.enabled} editable busy={busy} onChange={(v) => onPatch({ enabled: v })} t={t} />
      ) : (
        <Row label={label} value={said} />
      )}
      {/* Off, it has no hours to choose (the partial state): only its switch. */}
      {editable && notice.enabled ? (
        <View style={styles.chipsRow}>
          <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chips} accessibilityRole="radiogroup">
            {hoursOffered(notice.min, notice.max, notice.hours, presets).map((h) => (
              // Two rows of «24 h» chips: each says which notice it is (WCAG 2.4.6).
              <Chip
                key={h}
                label={t("reservas.settings.hoursN", { h })}
                accessibilityLabel={t("reservas.settings.notices.choice", { notice: label, h })}
                on={notice.hours === h}
                disabled={busy}
                onPress={() => {
                  if (notice.hours !== h) onPatch({ hours: h });
                }}
              />
            ))}
          </ScrollView>
        </View>
      ) : null}
      {error ? (
        <View style={styles.errorRow}>
          <FieldError text={error} />
        </View>
      ) : null}
    </View>
  );
}

/** «Desde» or «Hasta» of the hours without notices: whole hours in the business's format. */
function HourChips({ edge, hours, value, busy, label, onPick, t }: { edge: string; hours: number[]; value: number; busy: boolean; label: (h: number) => string; onPick: (h: number) => void; t: T }) {
  return (
    <View style={styles.edge}>
      <Text variant="footnote" tone="mutedForeground" importantForAccessibility="no" accessibilityElementsHidden>
        {edge}
      </Text>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.chips} accessibilityRole="radiogroup">
        {hours.map((h) => (
          <Chip
            key={h}
            label={label(h)}
            accessibilityLabel={t("reservas.settings.quiet.choice", { edge, time: label(h) })}
            on={value === h}
            disabled={busy}
            onPress={() => {
              if (value !== h) onPick(h);
            }}
          />
        ))}
      </ScrollView>
    </View>
  );
}

/**
 * A refused change of the notices (422 with `field`), in the app's words and
 * with the margins the API gave; `null` for anything else, which the screen
 * says as before (a toast). The order of the two notices is refused at the
 * second (contracts/reservas-settings.md), whichever was changed.
 */
export function noticeErrorOf(e: unknown, patch: ConfigPatch, config: ResConfig, t: T, style: TimeStyle): FieldErrorAt | null {
  if (!(e instanceof ApiError) || e.status !== 422) return null;
  const field = typeof e.info.field === "string" ? e.info.field : "";
  if (field !== "notices" && !field.startsWith("notices.")) return null;
  const said = (text: string): FieldErrorAt => ({ field, text });
  const n = config.notices;
  if (field === "notices" && config.mode === "capacity") return said(t("reservas.settings.notices.error.capacity"));
  if (!n) return said(t("reservas.settings.notices.error.other"));
  const time = (h: number) => timeOf(h * 60, style);
  switch (field) {
    case "notices.first.hours":
      return said(t("reservas.settings.notices.error.first", { min: n.first.min, max: n.first.max }));
    case "notices.second.hours": {
      const first = patch.notices?.first?.hours ?? n.first.hours;
      const second = patch.notices?.second?.hours ?? n.second.hours;
      const inside = second >= n.second.min && second <= n.second.max;
      return said(inside && second >= first ? t("reservas.settings.notices.error.order") : t("reservas.settings.notices.error.second", { min: n.second.min, max: n.second.max }));
    }
    case "notices.quiet.from":
      return said(oneFullStop(t("reservas.settings.notices.error.from", { min: time(n.quiet.fromMin), max: time(n.quiet.fromMax) })));
    case "notices.quiet.until":
      return said(oneFullStop(t("reservas.settings.notices.error.until", { min: time(n.quiet.untilMin), max: time(n.quiet.untilMax) })));
    default:
      return said(t("reservas.settings.notices.error.other"));
  }
}

/** The week's hours as runs of days that say the same: «Lunes a sábado», «Domingo». */
type Weekday = 1 | 2 | 3 | 4 | 5 | 6 | 7;

function hourRuns(config: ResConfig, style: TimeStyle, t: T): { from: Weekday; days: string; text: string }[] {
  const cap = config.capacity;
  const textOf = (wd: Weekday): string => {
    const spans = config.hours.filter((h) => h.weekday === wd);
    if (spans.length === 0) return t("reservas.settings.closed");
    if (!cap) return spans.map((s) => `${timeOf(s.open, style)}–${timeOf(s.close, style)}`).join(", ");
    return (
      cap.shifts
        .filter((s) => !cap.closed.some((c) => c.weekday === wd && (c.shift === null || c.shift === s.name)))
        .map((s) => t("reservas.settings.shift", { name: s.name, from: timeOf(s.from, style), to: timeOf(s.to, style) }))
        .join(" · ") || t("reservas.settings.closed")
    );
  };
  const runs: { from: Weekday; to: Weekday; text: string }[] = [];
  for (const wd of [1, 2, 3, 4, 5, 6, 7] as const) {
    const text = textOf(wd);
    const last = runs[runs.length - 1];
    if (last && last.text === text) last.to = wd;
    else runs.push({ from: wd, to: wd, text });
  }
  return runs.map((r) => ({
    from: r.from,
    text: r.text,
    days:
      r.from === r.to
        ? t(`reservas.weekday.${r.from}`)
        : t("reservas.settings.days", { from: t(`reservas.weekday.${r.from}`), to: t(`reservas.weekday.${r.to}`).toLocaleLowerCase() }),
  }));
}

const styles = StyleSheet.create({
  stack: { gap: 20 },
  stackSmall: { gap: 12 },
  block: { gap: 8, paddingHorizontal: 16, paddingVertical: 12 },
  chips: { gap: 8, paddingVertical: 2 },
  numberRow: { flexDirection: "row", alignItems: "center", gap: 4, minHeight: TOUCH, paddingLeft: 16, paddingRight: 8, paddingVertical: 6 },
  num: { minWidth: 32, textAlign: "center", fontVariant: ["tabular-nums"] },
  blockRow: { flexDirection: "row", alignItems: "center", gap: 8, paddingLeft: 16, paddingRight: 8, paddingVertical: 10 },
  flex: { flex: 1, minWidth: 0 },
  note: { paddingHorizontal: 4 },
  chipsRow: { paddingHorizontal: 16, paddingBottom: 12 },
  edge: { gap: 6 },
  errorRow: { paddingHorizontal: 16, paddingBottom: 12 },
});
