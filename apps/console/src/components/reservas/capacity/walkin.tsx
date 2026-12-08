"use client";

import * as React from "react";
import { toast } from "sonner";

import { Button, Dialog, DialogContent, DialogHeader, DialogTitle, Field, Input, Skeleton } from "@nexus/ui";

import { addWaitlistAction, capacitySlotsAction, walkinAction } from "@/app/(console)/reservas/actions";
import { useDiscardGuard } from "@/components/use-discard-guard";
import type { CapacitySlots } from "@/lib/backend/reservas";
import { settleAction } from "@/lib/settle-action";

import { ContactField, useContactChoice } from "../contact-field";
import { useReservas, useWords } from "../context";
import { fromMinutes, toMinutes } from "../model/dates";
import { useIdempotencyKey } from "../model/idempotency";
import { PHONE_PROBLEM_KEY, phoneProblem } from "../model/phone";
import { useActionLoad } from "../model/use-load";
import { currentSlotTime, nextSlotTime } from "../model/occupancy";
import { Stepper, useWrite } from "../shared";

export type WalkinVerdict =
  | { kind: "closed"; next: string | null }
  | { kind: "fits"; time: string; present: number; leftAfter: number; until: string }
  | { kind: "full"; time: string; present: number; firstFit: string | null };

/**
 * Whether a walk-in of `people` fits now (pure, so the three sentences are
 * testable). Walk-ins use the whole capacity in the slot in course (spec
 * Requisito 4.3): the slot's `left` is already counted that way when asked
 * with `walkin=true`.
 */
export function walkinVerdict(slots: CapacitySlots, people: number, nowMinutes: number, step: number, stay: number, seats: number): WalkinVerdict {
  const times = slots.slots.map((s) => s.time);
  const current = currentSlotTime(times, nowMinutes, step);
  if (!current || slots.closed) return { kind: "closed", next: slots.closed ? null : nextSlotTime(times, nowMinutes) };
  const slot = slots.slots.find((s) => s.time === current)!;
  const present = Math.max(0, seats - slot.left);
  const fits = slot.fits || (slot.why === "past" && slot.left >= people);
  if (fits) return { kind: "fits", time: current, present, leftAfter: Math.max(0, slot.left - people), until: fromMinutes(toMinutes(current) + stay) };
  return { kind: "full", time: current, present, firstFit: slots.first_fit };
}

/**
 * «Llega alguien sin reserva» (spec 043, T024): −/+ people, an optional name,
 * and the answer of the API for the slot in course — «Registrar llegada» if
 * it fits, «Apuntar en lista de espera» for the first slot that does if not,
 * or when the next service starts.
 *
 * Spec 086 (2.1, 2.4): with the Inbox, the name offers the client's contacts.
 * A contact picked travels with the arrival; one without a phone gets a phone
 * next to it, optional for the arrival (the person is already there) and
 * required when it does not fit and goes on the waitlist, as any entry.
 */
export function WalkinBox({ onDone, onDirty, bare = false }: { onDone?: () => void; onDirty?: (dirty: boolean) => void; bare?: boolean }) {
  const { t, today, nowMinutes, settings, hasInbox } = useReservas();
  const words = useWords();
  const write = useWrite();
  const key = useIdempotencyKey();
  const cap = settings.capacity;
  const [people, setPeople] = React.useState(2);
  const choice = useContactChoice(null);
  const { name, phone } = choice;
  const [busy, setBusy] = React.useState(false);
  const [nameError, setNameError] = React.useState(false);
  const [phoneTouched, setPhoneTouched] = React.useState(false);
  const [reload, setReload] = React.useState(0);
  // Spec 056 (12.3): what is written is not lost on a stray close.
  const dirty = people !== 2 || choice.dirty;
  React.useEffect(() => onDirty?.(dirty), [dirty, onDirty]);

  const check = useActionLoad(`${today}|${people}|${reload}`, () => settleAction(capacitySlotsAction({ date: today, party_size: people, walkin: true })), {
    delayMs: 250,
  });

  const verdict =
    check.kind === "ok" && cap
      ? walkinVerdict(check.data, people, nowMinutes, cap.schedule.step_minutes, cap.stay_minutes, cap.seats)
      : null;
  const firstFit = verdict?.kind === "full" && settings.waitlist.enabled ? verdict.firstFit : null;

  // Spec 086 (2.4): the phone of a contact without one — optional for the arrival,
  // required for a waitlist entry. Only something written, or required, is checked.
  const phoneRequired = choice.needsPhone && firstFit !== null;
  const problem = choice.needsPhone && (phoneRequired || phone.trim()) ? phoneProblem(phone) : null;
  const phoneError =
    phoneTouched && problem
      ? t(problem === "required" ? "reservas.wl.add.phoneRequired" : PHONE_PROBLEM_KEY[problem])
      : null;
  const contact = {
    ...(choice.customerId ? { customer_id: choice.customerId } : {}),
    ...(choice.needsPhone && phone.trim() ? { phone: phone.trim() } : {}),
  };

  async function register() {
    setPhoneTouched(true);
    if (problem) return;
    setBusy(true);
    const payload = { party_size: people, name: name.trim() || null, ...contact };
    const res = await write(() => settleAction(walkinAction({ ...payload, idempotencyKey: key.take(payload) })), { success: t("reservas.walkin.done") });
    setBusy(false);
    if (res.ok) {
      key.done();
      // Spec 086 (2.6): the phone written was another contact's, so it stayed on this booking only.
      if (res.data.phone_kept_on_booking) toast.message(t("reservas.contact.phoneKept.booking"));
      choice.reset();
      onDone?.();
    } else if (res.status === 409) setReload((n) => n + 1);
    else if (res.code === "contact_not_found") choice.drop();
  }

  async function waitlist(time: string) {
    if (!name.trim()) {
      setNameError(true);
      return;
    }
    setPhoneTouched(true);
    if (problem) return;
    setBusy(true);
    const { phone: written, ...rest } = contact;
    const payload = { name: name.trim(), phone: written ?? null, party_size: people, date: today, time, in_person: true, ...rest };
    const res = await write(() => settleAction(addWaitlistAction({ ...payload, idempotencyKey: key.take(payload) })), {
      success: t("reservas.walkin.waitlisted", { theTime: words.theTime(time) }),
    });
    setBusy(false);
    if (res.ok) {
      key.done();
      if (res.data.phone_kept_on_booking) toast.message(t("reservas.contact.phoneKept.waitlist"));
      choice.reset();
      onDone?.();
    } else if (res.code === "contact_not_found") choice.drop();
  }

  const body = (
    <div className="flex min-w-0 flex-col gap-3">
      {verdict && verdict.kind !== "closed" && cap ? (
        <p className="text-xs text-muted-foreground">
          {t("reservas.walkin.context", { theTime: words.theTime(verdict.time), present: verdict.present, seats: cap.seats })}
        </p>
      ) : null}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm">{t("reservas.walkin.people")}</span>
        <Stepper label={t("reservas.walkin.people")} value={people} onChange={setPeople} min={1} max={cap?.seats} />
      </div>
      <ContactField
        choice={choice}
        enabled={hasInbox}
        label={t("reservas.walkin.name")}
        optionalLabel={t("reservas.optional")}
        error={nameError && !name.trim() ? t("reservas.form.nameRequired") : null}
        // In the dialog only the verdict and a button go below: the list goes in the flow, or the dialog
        // (which scrolls) would cut it. The rail's box has nothing that clips it.
        inline={bare}
      />
      {choice.picked && choice.needsPhone ? (
        <Field
          label={t("reservas.form.phone")}
          required={phoneRequired}
          requiredLabel={t("reservas.required")}
          optionalLabel={t("reservas.optional")}
          hint={t(phoneRequired ? "reservas.contact.noPhone" : "reservas.contact.noPhone.optional", { name: choice.name })}
          error={phoneError}
        >
          {(a11y) => (
            <Input
              {...a11y}
              type="tel"
              inputMode="tel"
              value={phone}
              onChange={(e) => choice.setPhone(e.target.value)}
              onBlur={() => setPhoneTouched(true)}
              placeholder={t("reservas.form.phone.placeholder")}
              autoComplete="off"
              maxLength={32}
            />
          )}
        </Field>
      ) : null}
      <div aria-live="polite" className="min-h-10 text-sm text-pretty">
        {check.kind === "loading" ? (
          <div role="status" aria-label={t("reservas.walkin.checking")}>
            <Skeleton className="h-4 w-3/4" />
          </div>
        ) : check.kind === "error" ? (
          <span role="alert" className="flex flex-wrap items-center gap-2 text-destructive">
            {t("common.error.backend")}
            <Button size="xs" variant="outline" onClick={() => setReload((n) => n + 1)}>
              {t("common.retry")}
            </Button>
          </span>
        ) : verdict?.kind === "fits" ? (
          t("reservas.walkin.fits", { left: verdict.leftAfter, theTime: words.theTime(verdict.until) })
        ) : verdict?.kind === "full" ? (
          verdict.firstFit ? (
            t("reservas.walkin.noFit", { count: people, unit: words.unitFor(people), time: words.time(verdict.firstFit) })
          ) : (
            t("reservas.walkin.noFitToday", { count: people, unit: words.unitFor(people) })
          )
        ) : verdict?.kind === "closed" ? (
          verdict.next ? (
            t("reservas.walkin.closed", { theTime: words.theTime(verdict.next) })
          ) : (
            t("reservas.walkin.closedToday")
          )
        ) : null}
      </div>
      {firstFit ? (
        <Button onClick={() => void waitlist(firstFit)} loading={busy} disabled={phoneError !== null}>
          {t("reservas.walkin.waitlist")}
        </Button>
      ) : (
        <Button onClick={() => void register()} loading={busy} disabled={verdict?.kind !== "fits" || phoneError !== null}>
          {t("reservas.walkin.register")}
        </Button>
      )}
    </div>
  );

  if (bare) return body;
  return (
    <section className="flex flex-col gap-3 rounded-md border border-border bg-card p-4">
      <h3 className="text-sm font-medium">{t("reservas.walkin.title")}</h3>
      {body}
    </section>
  );
}

/** The same box from the header's «Llegada sin reserva». */
export function WalkinDialog({ onClose }: { onClose: () => void }) {
  const { t } = useReservas();
  // Spec 056 (12.3): the people or the name written are not lost on a stray close.
  const [dirty, setDirty] = React.useState(false);
  const guard = useDiscardGuard(dirty, onClose);
  return (
    <>
      <Dialog open onOpenChange={guard.onOpenChange}>
        {/* Within the screen and scrolling, as the other dialogs (UI review). The client field's list goes in
            the flow here (`bare`), so it grows the dialog instead of being cut at its edge. */}
        <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>{t("reservas.walkin.title")}</DialogTitle>
          </DialogHeader>
          <WalkinBox bare onDone={onClose} onDirty={setDirty} />
        </DialogContent>
      </Dialog>
      {guard.dialog}
    </>
  );
}
