"use client";

import * as React from "react";
import { toast } from "sonner";

import { Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, Field, Input } from "@nexus/ui";

import { addWaitlistAction } from "@/app/(console)/reservas/actions";
import { useDiscardGuard } from "@/components/use-discard-guard";
import { settleAction } from "@/lib/settle-action";

import { ContactField, useContactChoice } from "../contact-field";
import { useReservas } from "../context";
import { addDays, formatMinutes, isDay } from "../model/dates";
import { useIdempotencyKey } from "../model/idempotency";
import { PHONE_PROBLEM_KEY, phoneProblem } from "../model/phone";
import { Chip, FailureNote, plainFailure, writeFailure, type WriteFailure } from "../shared";

/** «Cualquier hueco hasta» starts a week ahead: the design's «Cualquier hueco esta semana». */
const DEFAULT_UNTIL_DAYS = 7;

/**
 * «Apuntar a alguien» of Servicios (spec 043, T025; design §3.1 «el equipo
 * también puede apuntar»): a loose entry, without a booking — the name, the
 * phone (spec 064, 3.7: required, as when booking, because an offer of a slot
 * only reaches someone by WhatsApp), the service, «Con» someone or anyone, and
 * the last day any opening is good for. `POST /waitlist` with the submit's Idempotency-Key, kept on a retry.
 *
 * Spec 056: it validates like «Nueva reserva» (11.1) — each field says what is
 * missing when one leaves it, and «Apuntar» waits until the name, the service
 * and a valid phone are there — and closing with something written asks (12.3).
 */
export function AddWaitlistDialog({ onClose }: { onClose: () => void }) {
  const { t, data, settings, today, refresh, hasInbox } = useReservas();
  const key = useIdempotencyKey();
  const services = data.services ?? [];
  const team = data.staff ?? [];

  // Spec 086 (requisito 2): the client — a name and a phone, or a contact picked.
  const choice = useContactChoice(null);
  const { name, phone } = choice;
  const firstService = services.length === 1 ? services[0]!.id : "";
  const [serviceId, setServiceId] = React.useState(firstService);
  const [staffId, setStaffId] = React.useState("");
  const [until, setUntil] = React.useState(addDays(today, DEFAULT_UNTIL_DAYS));
  const [touched, setTouched] = React.useState(false);
  // Spec 064: the phone says what is wrong only once it was left, or on «Apuntar».
  const [phoneTouched, setPhoneTouched] = React.useState(false);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<WriteFailure | null>(null);

  const service = services.find((s) => s.id === serviceId) ?? null;
  const doers = team.filter((p) => !service || service.staff === "all" || service.staff_ids.includes(p.id));
  // Someone who does not do the chosen service is not a choice any more: anyone.
  const staffFor = doers.some((p) => p.id === staffId) ? staffId : "";
  const lastDay = addDays(today, settings.agent.max_days_ahead);

  const nameOk = name.trim() !== "";
  const problem = phoneProblem(phone);
  const phoneOk = problem === null;
  const phoneError =
    phoneTouched && problem ? t(problem === "required" ? "reservas.wl.add.phoneRequired" : PHONE_PROBLEM_KEY[problem]) : null;
  const untilOk = isDay(until) && until >= today;
  const ready = nameOk && phoneOk && !!service && untilOk;
  const dirty = choice.dirty || serviceId !== firstService || staffId !== "" || until !== addDays(today, DEFAULT_UNTIL_DAYS);
  const guard = useDiscardGuard(dirty, onClose);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setTouched(true);
    setPhoneTouched(true);
    setError(null);
    if (!ready || !service) return;
    setBusy(true);
    try {
      const payload = {
        name: name.trim(),
        phone: phone.trim(),
        service_id: service.id,
        staff_id: staffFor || null,
        date: null,
        until,
        ...(choice.customerId ? { customer_id: choice.customerId } : {}),
      };
      const res = await settleAction(addWaitlistAction({ ...payload, idempotencyKey: key.take(payload) }));
      if (res.ok) {
        key.done();
        toast.success(t("reservas.wl.add.done", { name: payload.name }));
        // Spec 086 (2.6): the phone written was another contact's, so it stayed on this entry only.
        if (res.data.phone_kept_on_booking) toast.message(t("reservas.contact.phoneKept.waitlist"));
        refresh();
        onClose();
        return;
      }
      setError(writeFailure(t, res));
      // Spec 086 (contract §3): the contact picked is gone; what is written stays, to add them without it.
      if (res.code === "contact_not_found") choice.drop();
      if (res.status === 412) refresh();
    } catch {
      setError(plainFailure(t("common.error.backend")));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Dialog open onOpenChange={guard.onOpenChange}>
        <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-lg">
          <form onSubmit={submit} className="grid gap-4" noValidate>
            <DialogHeader>
              <DialogTitle>{t("reservas.wl.add.title")}</DialogTitle>
              <DialogDescription>{t("reservas.wl.add.subtitle")}</DialogDescription>
            </DialogHeader>

            <div className="grid gap-4 sm:grid-cols-2">
              <ContactField
                choice={choice}
                enabled={hasInbox}
                label={t("reservas.form.client")}
                required
                requiredLabel={t("reservas.required")}
                error={touched && !nameOk ? t("reservas.wl.add.nameRequired") : null}
                placeholder={t("reservas.form.client.placeholder")}
                onBlur={() => setTouched(true)}
              />
              <Field
                label={t("reservas.form.phone")}
                required
                requiredLabel={t("reservas.required")}
                hint={choice.picked && choice.needsPhone ? t("reservas.contact.noPhone", { name: choice.name }) : t("reservas.wl.add.phone.hint")}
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
            </div>

            <fieldset className="grid gap-2" aria-describedby={touched && !service ? "reservas-wl-add-service-error" : undefined}>
              <legend className="mb-2 text-sm font-medium">{t("reservas.form.service")}</legend>
              <div className="flex min-w-0 flex-wrap gap-2">
                {services.map((s) => (
                  <Chip key={s.id} pressed={s.id === serviceId} onClick={() => setServiceId(s.id)}>
                    <span className="truncate">{t("reservas.form.serviceChip", { name: s.name, duration: formatMinutes(s.duration_minutes) })}</span>
                  </Chip>
                ))}
              </div>
              {touched && !service ? (
                <p id="reservas-wl-add-service-error" role="alert" className="text-xs text-destructive text-pretty">
                  {t("reservas.wl.add.serviceRequired")}
                </p>
              ) : null}
            </fieldset>

            {doers.length > 1 ? (
              <fieldset className="grid gap-2">
                <legend className="mb-2 text-sm font-medium">{t("reservas.form.staff")}</legend>
                <div className="flex min-w-0 flex-wrap gap-2">
                  <Chip pressed={staffFor === ""} onClick={() => setStaffId("")}>
                    {t("reservas.form.staff.any")}
                  </Chip>
                  {doers.map((p) => (
                    <Chip key={p.id} pressed={p.id === staffFor} onClick={() => setStaffId(p.id)}>
                      <span className="truncate">{p.name}</span>
                    </Chip>
                  ))}
                </div>
              </fieldset>
            ) : null}

            <Field
              label={t("reservas.wl.add.until")}
              hint={t("reservas.wl.add.until.hint")}
              error={touched && !untilOk ? t("reservas.wl.add.untilInvalid") : null}
              className="sm:max-w-60"
            >
              {(a11y) => <Input {...a11y} type="date" min={today} max={lastDay} value={until} onChange={(e) => setUntil(e.target.value)} />}
            </Field>

            <FailureNote failure={error} />

            <DialogFooter>
              <Button type="button" variant="outline" onClick={guard.close}>
                {t("common.cancel")}
              </Button>
              <Button type="submit" loading={busy} disabled={!ready}>
                {t("reservas.wl.add.save")}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
      {guard.dialog}
    </>
  );
}
