import { describe, expect, it, vi } from "vitest";

const h = await vi.hoisted(async () => (await import("@/test/actions")).actionHarness());
vi.mock("@/lib/principal", () => h.principalModule);
vi.mock("@/lib/backend", () => h.backendModule);
vi.mock("next/cache", () => h.cacheModule);

const actions = await import("../actions");
const { servicesSettings } = await import("@/components/reservas/model/__tests__/fixtures");

const ID = "5b0a5f0e-7c2d-4c39-9d6f-1e1c9f3a1b22";
const STAFF = "8c1d2e3f-4a5b-4c6d-8e7f-9a0b1c2d3e4f";
const SERVICE = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d";
const KEY = "0f8b2c3e-6a1d-4b7e-9c2f-1a2b3c4d5e6f";
const forbidden = { ok: false, status: 403, message: "forbidden" };

/** Spec 043 (T021): Reservas's actions are for a client person with the module, nobody else. */
describe("reservas actions", () => {
  it("create a booking with the submit's Idempotency-Key, never in the body", async () => {
    h.setClient(["panel", "reservas"]);
    h.backend.reservasCreateBooking.mockResolvedValue({ id: ID });
    const r = await actions.createBookingAction({
      date: "2026-10-23",
      time: "10:00",
      staff_id: STAFF,
      service_id: SERVICE,
      contact: { name: "  Ana Pérez ", phone: "+56 9 1111 2222" },
      join_waitlist: true,
      idempotencyKey: KEY,
    });
    expect(r).toEqual({ ok: true, data: { id: ID } });
    expect(h.backend.reservasCreateBooking).toHaveBeenCalledWith(
      {
        date: "2026-10-23",
        time: "10:00",
        staff_id: STAFF,
        service_id: SERVICE,
        contact: { name: "Ana Pérez", phone: "+56 9 1111 2222" },
        note: null,
        join_waitlist: true,
        notify: true,
      },
      KEY,
    );
  });

  it("spec 064 (3.1, 3.2): a booking made by hand needs a phone with its country prefix, checked before asking the API", async () => {
    h.setClient(["reservas"]);
    const before = h.backend.reservasCreateBooking.mock.calls.length;
    const body = { date: "2026-10-23", time: "10:00", staff_id: STAFF, service_id: SERVICE, idempotencyKey: KEY };
    for (const phone of [null, "", "600123456", "+34 600", "+34 6oo 123 456"]) {
      await expect(actions.createBookingAction({ ...body, contact: { name: "Ana Pérez", phone } })).rejects.toThrow();
    }
    expect(h.backend.reservasCreateBooking.mock.calls.length).toBe(before);
    // Spec 064 (3.7): putting someone on the waitlist from the console needs the phone too…
    for (const phone of [null, "", "600123456", "+34 600"]) {
      await expect(actions.addWaitlistAction({ name: "Ana", phone, service_id: SERVICE, staff_id: null, date: null, until: null, idempotencyKey: KEY })).rejects.toThrow();
      await expect(actions.addWaitlistAction({ name: "Ana", phone, party_size: 2, date: "2026-10-23", time: "20:30", idempotencyKey: KEY })).rejects.toThrow();
    }
    expect(h.backend.reservasAddWaitlist).not.toHaveBeenCalled();
    // …except someone who is there, at the door of an Aforo business.
    h.backend.reservasAddWaitlist.mockResolvedValue({ id: ID });
    await actions.addWaitlistAction({ name: "Ana", phone: null, party_size: 2, date: "2026-10-23", time: "20:30", in_person: true, idempotencyKey: KEY });
    expect(h.backend.reservasAddWaitlist).toHaveBeenCalledWith({ name: "Ana", phone: null, party_size: 2, date: "2026-10-23", time: "20:30", in_person: true }, KEY);
  });

  it("move, cancel and every transition carry the version they read (If-Match)", async () => {
    h.setClient(["reservas"]);
    await actions.moveBookingAction({ id: ID, version: 3, date: "2026-10-24", time: "11:30", notify: false });
    expect(h.backend.reservasMoveBooking).toHaveBeenCalledWith(ID, { date: "2026-10-24", time: "11:30", notify: false }, 3);
    // Enmienda 2026-10-22: «Cambiar» of Aforo sends the note — trimmed, and `null` clears it.
    await actions.moveBookingAction({ id: ID, version: 3, date: "2026-10-24", time: "21:00", party_size: 4, note: "  Terraza ", notify: true });
    expect(h.backend.reservasMoveBooking).toHaveBeenLastCalledWith(ID, { date: "2026-10-24", time: "21:00", party_size: 4, note: "Terraza", notify: true }, 3);
    await actions.moveBookingAction({ id: ID, version: 3, date: "2026-10-24", time: "21:00", note: null, notify: true });
    expect(h.backend.reservasMoveBooking).toHaveBeenLastCalledWith(ID, { date: "2026-10-24", time: "21:00", note: null, notify: true }, 3);
    await actions.cancelBookingAction({ id: ID, version: 4, notify: true, offer_slot: true });
    expect(h.backend.reservasCancelBooking).toHaveBeenCalledWith(ID, { notify: true, offer_slot: true }, 4);
    for (const action of ["confirm", "request_confirmation", "arrive", "noshow", "undo"] as const) {
      await actions.bookingTransitionAction({ id: ID, version: 5, action });
      expect(h.backend.reservasTransition).toHaveBeenLastCalledWith(ID, action, 5);
    }
  });

  it("a stale version and a taken slot travel back with their code and info", async () => {
    h.setClient(["reservas"]);
    h.fail("reservasMoveBooking", 412, "", "stale");
    expect(await actions.moveBookingAction({ id: ID, version: 1, notify: true })).toMatchObject({ ok: false, status: 412, code: "stale" });
    h.fail("reservasCreateBooking", 409, "", "slot_taken", { first_fit: { date: "2026-10-23", time: "21:30" } });
    const r = await actions.createBookingAction({
      date: "2026-10-23",
      time: "21:00",
      party_size: 10,
      contact: { name: "Grupo", phone: "+56 9 1111 2222" },
      idempotencyKey: KEY,
    });
    expect(r).toMatchObject({ ok: false, status: 409, code: "slot_taken", info: { first_fit: { time: "21:30" } } });
  });

  it("settings go with If-Match; mode and kind are not editable", async () => {
    h.setClient(["reservas"]);
    await actions.patchSettingsAction({ version: 4, patch: { waitlist: { enabled: true, lead_minutes: 240 } } });
    expect(h.backend.reservasPatchSettings).toHaveBeenCalledWith({ waitlist: { enabled: true, lead_minutes: 240 } }, 4);
    await expect(actions.patchSettingsAction({ version: 4, patch: { mode: "services" } })).rejects.toThrow();
    await expect(actions.patchSettingsAction({ version: 4, patch: { waitlist: { lead_minutes: 90 } } })).rejects.toThrow();
    await expect(actions.patchSettingsAction({ version: 4, patch: { capacity: { stay_minutes: 100 } } })).rejects.toThrow();
  });

  it("spec 091 (5.1): the two notices and the quiet window reach the API as they are", async () => {
    h.setClient(["reservas"]);
    const notices = { first: { enabled: true, hours: 48 }, second: { enabled: false, hours: 6 }, quiet: { from: 22, until: 7 } };
    await actions.patchSettingsAction({ version: 4, patch: { notices } });
    expect(h.backend.reservasPatchSettings).toHaveBeenCalledWith({ notices }, 4);
    await expect(actions.patchSettingsAction({ version: 4, patch: { notices: { third: { enabled: true } } } })).rejects.toThrow();
  });

  it("hours (spec 056): only the touched days, with the revision read", async () => {
    h.setClient(["reservas"]);
    const days = { tue: [{ open: "10:00", close: "18:00" }], sun: [] };
    await actions.patchBusinessHoursAction({ revision: 3, days });
    expect(h.backend.reservasPatchBusinessHours).toHaveBeenCalledWith({ revision: 3, days });
    // Up to six shifts, night ones too (they close the next day), and 24:00 closes.
    const six = Array.from({ length: 6 }, (_, i) => ({ open: `${String(8 + 2 * i).padStart(2, "0")}:00`, close: `${String(9 + 2 * i).padStart(2, "0")}:00` }));
    await actions.patchBusinessHoursAction({ revision: 3, days: { mon: six, fri: [{ open: "22:00", close: "02:00" }], sat: [{ open: "00:00", close: "24:00" }] } });
    expect(h.backend.reservasPatchBusinessHours).toHaveBeenCalledTimes(2);
  });

  it("hours (spec 056): a rule that fails is a 422 with its code and day, without asking the API", async () => {
    h.setClient(["reservas"]);
    h.backend.reservasPatchBusinessHours.mockClear();
    const seven = Array.from({ length: 7 }, (_, i) => ({ open: `0${i}:00`, close: `0${i}:30` }));
    for (const [days, code, day] of [
      [{ wed: seven }, "too_many_shifts", "wed"],
      [{ wed: [{ open: "10:07", close: "12:00" }] }, "bad_step", "wed"],
      [{ thu: [{ open: "09:00", close: "13:00" }, { open: "12:00", close: "15:00" }] }, "overlap", "thu"],
    ] as const) {
      expect(await actions.patchBusinessHoursAction({ revision: 3, days })).toEqual({
        ok: false,
        status: 422,
        message: "invalid",
        code,
        info: expect.objectContaining({ day }),
      });
    }
    expect(h.backend.reservasPatchBusinessHours).not.toHaveBeenCalled();
    await expect(actions.patchBusinessHoursAction({ days: {} })).rejects.toThrow();
  });

  it("services (spec 056): the ficha's rules, said as a 422 with the field", async () => {
    h.setClient(["reservas"]);
    h.backend.reservasCreateService.mockClear();
    const base = { name: "Masaje", duration_minutes: 50, price: { kind: "free" }, staff_ids: null, idempotencyKey: KEY };
    await actions.createServiceAction(base);
    expect(h.backend.reservasCreateService).toHaveBeenCalledWith({ name: "Masaje", duration_minutes: 50, price: { kind: "free" }, staff_ids: null }, KEY);
    for (const [patch, code, field] of [
      [{ duration_minutes: 7 }, "bad_duration", "duration_min"],
      [{ duration_minutes: 485 }, "bad_duration", "duration_min"],
      [{ price: { kind: "amount", amount_minor: 10 ** 12 + 1 } }, "amount_too_large", "price"],
      [{ price: { kind: "amount" } }, "price_amount_required", "price"],
      [{ category: "x".repeat(41) }, "category_too_long", "category"],
    ] as const) {
      const failed = { ok: false, status: 422, message: "invalid", code, info: { field } };
      expect(await actions.createServiceAction({ ...base, ...patch })).toEqual(failed);
      expect(await actions.updateServiceAction({ id: SERVICE, ...patch })).toEqual(failed);
    }
    expect(h.backend.reservasCreateService).toHaveBeenCalledTimes(1);
    // Only what changed travels; the name is never sent on an edit.
    await actions.updateServiceAction({ id: SERVICE, price: { kind: "amount", amount_minor: 20000 } });
    expect(h.backend.reservasUpdateService).toHaveBeenLastCalledWith(SERVICE, { price: { kind: "amount", amount_minor: 20000 } });
    await expect(actions.updateServiceAction({ id: SERVICE, name: "Otro" })).rejects.toThrow();
  });

  it("staff (spec 056, 11.3): an email of 254 characters at most", async () => {
    h.setClient(["reservas"]);
    await actions.createStaffAction({ name: "Nora", email: "nora@cultor.cl", hours: null, idempotencyKey: KEY });
    await expect(actions.createStaffAction({ name: "Nora", email: `${"a".repeat(250)}@x.co`, hours: null, idempotencyKey: KEY })).rejects.toThrow();
  });

  it("each professional's calendar: connect, look again, list, choose and let go", async () => {
    h.setClient(["reservas"]);
    await actions.connectStaffCalendarAction({ id: STAFF });
    expect(h.backend.reservasConnectStaffCalendar).toHaveBeenCalledWith(STAFF);
    // Spec 097 (7.5): the link to send is the 7-day one, with its own page; it can be voided.
    await actions.staffCalendarLinkAction({ id: STAFF });
    expect(h.backend.reservasStaffCalendarLink).toHaveBeenCalledWith(STAFF);
    await actions.revokeStaffCalendarLinkAction({ id: STAFF });
    expect(h.backend.reservasRevokeStaffCalendarLink).toHaveBeenCalledWith(STAFF);
    await actions.refreshStaffCalendarAction({ id: STAFF });
    expect(h.backend.reservasRefreshStaffCalendar).toHaveBeenCalledWith(STAFF);
    await actions.staffCalendarsAction({ id: STAFF });
    expect(h.backend.reservasStaffCalendars).toHaveBeenCalledWith(STAFF);
    await actions.staffCalendarAction({ id: STAFF, calendar_id: "lucia@agenda" });
    expect(h.backend.reservasSetStaffCalendar).toHaveBeenCalledWith(STAFF, "lucia@agenda");
    await actions.staffCalendarAction({ id: STAFF, calendar_id: null });
    expect(h.backend.reservasSetStaffCalendar).toHaveBeenCalledWith(STAFF, null);
    await expect(actions.staffCalendarAction({ id: "nope", calendar_id: null })).rejects.toThrow();
    await expect(actions.connectStaffCalendarAction({ id: "nope" })).rejects.toThrow();
    await expect(actions.staffCalendarLinkAction({ id: "nope" })).rejects.toThrow();

    h.setClient(["panel"]);
    await expect(actions.connectStaffCalendarAction({ id: STAFF })).resolves.toEqual(forbidden);
    await expect(actions.staffCalendarLinkAction({ id: STAFF })).resolves.toEqual(forbidden);
    await expect(actions.revokeStaffCalendarLinkAction({ id: STAFF })).resolves.toEqual(forbidden);
    await expect(actions.refreshStaffCalendarAction({ id: STAFF })).resolves.toEqual(forbidden);
    await expect(actions.staffCalendarsAction({ id: STAFF })).resolves.toEqual(forbidden);
    await expect(actions.staffCalendarAction({ id: STAFF, calendar_id: null })).resolves.toEqual(forbidden);
  });

  // Spec 100 (contract center-calendar.md): the all-bookings calendar, without an id.
  it("the all-bookings calendar: connect, link, void, look again, list, choose and let go", async () => {
    h.setClient(["reservas"]);
    await actions.connectCenterCalendarAction();
    expect(h.backend.reservasConnectCenterCalendar).toHaveBeenCalledWith();
    await actions.centerCalendarLinkAction();
    expect(h.backend.reservasCenterCalendarLink).toHaveBeenCalledWith();
    await actions.revokeCenterCalendarLinkAction();
    expect(h.backend.reservasRevokeCenterCalendarLink).toHaveBeenCalledWith();
    await actions.refreshCenterCalendarAction();
    expect(h.backend.reservasRefreshCenterCalendar).toHaveBeenCalledWith();
    await actions.centerCalendarsAction();
    expect(h.backend.reservasCenterCalendars).toHaveBeenCalledWith();
    await actions.centerCalendarAction({ calendar_id: "reservas@group" });
    expect(h.backend.reservasSetCenterCalendar).toHaveBeenCalledWith("reservas@group");
    await actions.centerCalendarAction({ calendar_id: null });
    expect(h.backend.reservasSetCenterCalendar).toHaveBeenCalledWith(null);
    await expect(actions.centerCalendarAction({ calendar_id: "" })).rejects.toThrow();
    await expect(actions.centerCalendarAction({})).rejects.toThrow();

    h.setClient(["panel"]);
    for (const act of [
      () => actions.connectCenterCalendarAction(),
      () => actions.centerCalendarLinkAction(),
      () => actions.revokeCenterCalendarLinkAction(),
      () => actions.refreshCenterCalendarAction(),
      () => actions.centerCalendarsAction(),
      () => actions.centerCalendarAction({ calendar_id: null }),
    ]) {
      await expect(act()).resolves.toEqual(forbidden);
    }
  });

  it("team, services, blocks, walk-ins and the waitlist reach their routes", async () => {
    h.setClient(["reservas"]);
    await actions.createStaffAction({ name: "Lucía", email: null, hours: null, idempotencyKey: KEY });
    expect(h.backend.reservasCreateStaff).toHaveBeenCalledWith({ name: "Lucía", email: null, hours: null }, KEY);
    await actions.createServiceAction({ name: "Corte", duration_minutes: 45, price: { kind: "amount", amount_minor: 15000 }, staff_ids: null, idempotencyKey: KEY });
    expect(h.backend.reservasCreateService).toHaveBeenCalledWith(
      { name: "Corte", duration_minutes: 45, price: { kind: "amount", amount_minor: 15000 }, staff_ids: null },
      KEY,
    );
    await actions.archiveStaffAction({ id: STAFF });
    expect(h.backend.reservasArchiveStaff).toHaveBeenCalledWith(STAFF);
    await actions.createBlockAction({ date: "2026-10-24", from: "20:00", until: "22:00", label: "Cena de empresa", idempotencyKey: KEY });
    expect(h.backend.reservasCreateBlock).toHaveBeenCalledWith(
      { date: "2026-10-24", from: "20:00", until: "22:00", label: "Cena de empresa" },
      KEY,
    );
    await actions.walkinAction({ party_size: 4, name: null, idempotencyKey: KEY });
    expect(h.backend.reservasWalkin).toHaveBeenCalledWith({ party_size: 4, name: null }, KEY);
    await actions.addWaitlistAction({ name: "Marta", phone: "+56 9 2222 3333", party_size: 2, date: "2026-10-23", time: "20:30", idempotencyKey: KEY });
    expect(h.backend.reservasAddWaitlist).toHaveBeenCalledWith(
      { name: "Marta", phone: "+56 9 2222 3333", party_size: 2, date: "2026-10-23", time: "20:30", in_person: false },
      KEY,
    );
    // Servicios: «Apuntar a alguien» — a service, anyone or someone, any opening until a day.
    await actions.addWaitlistAction({ name: "Rosa", phone: "+56 9 3333 4444", service_id: SERVICE, staff_id: null, date: null, until: "2026-10-29", idempotencyKey: KEY });
    expect(h.backend.reservasAddWaitlist).toHaveBeenLastCalledWith(
      { name: "Rosa", phone: "+56 9 3333 4444", service_id: SERVICE, staff_id: null, date: null, until: "2026-10-29" },
      KEY,
    );
    await actions.stopOfferAction({ id: ID });
    expect(h.backend.reservasStopOffer).toHaveBeenCalledWith(ID);
    await actions.capacitySlotsAction({ date: "2026-10-23", party_size: 4, walkin: true });
    expect(h.backend.reservasCapacitySlots).toHaveBeenCalledWith({ date: "2026-10-23", party_size: 4, walkin: true });
  });

  it("spec 086 (T039, R6, R7): the contacts are for whoever has Reservas and the Inbox, nobody else", async () => {
    const CONTACT = "2c3d4e5f-6a7b-4c8d-9e0f-1a2b3c4d5e6f";
    const summary = { id: CONTACT, name: "Gali", phone: null, username: "gali.ok", channels: ["instagram"], last_activity_at: null, has_avatar: true };
    h.setClient(["reservas", "inbox"]);
    h.backend.searchContacts.mockResolvedValue({ items: [summary] });
    expect(await actions.searchContactsAction({ q: "  gal " })).toEqual({ ok: true, data: { items: [summary] } });
    expect(h.backend.searchContacts).toHaveBeenCalledWith("gal");
    h.backend.getContact.mockResolvedValue(summary);
    expect(await actions.getContactAction({ id: CONTACT })).toEqual({ ok: true, data: summary });
    expect(h.backend.getContact).toHaveBeenCalledWith(CONTACT);
    // A contact that is not the client's, or does not exist: the API's 404 travels back as it is.
    h.fail("getContact", 404, "", null);
    expect(await actions.getContactAction({ id: CONTACT })).toMatchObject({ ok: false, status: 404 });
    // The API takes from 2 to 80 characters.
    await expect(actions.searchContactsAction({ q: "g" })).rejects.toThrow();
    await expect(actions.searchContactsAction({ q: "x".repeat(81) })).rejects.toThrow();
    await expect(actions.getContactAction({ id: "gali" })).rejects.toThrow();

    // Reservas without the Inbox (or the Inbox without Reservas), and a partner: no contacts.
    h.backend.searchContacts.mockClear();
    h.backend.getContact.mockClear();
    for (const modules of [["reservas"], ["inbox"]]) {
      h.setClient(modules);
      expect(await actions.searchContactsAction({ q: "gal" })).toEqual(forbidden);
      expect(await actions.getContactAction({ id: CONTACT })).toEqual(forbidden);
    }
    h.setRole("owner");
    expect(await actions.searchContactsAction({ q: "gal" })).toEqual(forbidden);
    expect(h.backend.searchContacts).not.toHaveBeenCalled();
    expect(h.backend.getContact).not.toHaveBeenCalled();
  });

  it("spec 086 (T039, contract §3): the contact picked travels with a booking, a waitlist entry and a walk-in", async () => {
    const CONTACT = "2c3d4e5f-6a7b-4c8d-9e0f-1a2b3c4d5e6f";
    h.setClient(["reservas", "inbox"]);
    await actions.createBookingAction({
      date: "2026-10-23",
      time: "10:00",
      staff_id: STAFF,
      service_id: SERVICE,
      contact: { name: "Gali", phone: "+34 600 111 222", customer_id: CONTACT },
      idempotencyKey: KEY,
    });
    expect(h.backend.reservasCreateBooking).toHaveBeenLastCalledWith(
      expect.objectContaining({ contact: { name: "Gali", phone: "+34 600 111 222", customer_id: CONTACT } }),
      KEY,
    );
    await actions.addWaitlistAction({ name: "Gali", phone: "+34 600 111 222", service_id: SERVICE, staff_id: null, date: null, until: null, customer_id: CONTACT, idempotencyKey: KEY });
    expect(h.backend.reservasAddWaitlist).toHaveBeenLastCalledWith(
      { name: "Gali", phone: "+34 600 111 222", service_id: SERVICE, staff_id: null, date: null, until: null, customer_id: CONTACT },
      KEY,
    );
    await actions.addWaitlistAction({ name: "Gali", phone: null, party_size: 2, date: "2026-10-23", time: "20:30", in_person: true, customer_id: CONTACT, idempotencyKey: KEY });
    expect(h.backend.reservasAddWaitlist).toHaveBeenLastCalledWith(
      { name: "Gali", phone: null, party_size: 2, date: "2026-10-23", time: "20:30", in_person: true, customer_id: CONTACT },
      KEY,
    );
    await actions.walkinAction({ party_size: 2, name: "Gali", customer_id: CONTACT, phone: "+34 600 111 222", idempotencyKey: KEY });
    expect(h.backend.reservasWalkin).toHaveBeenLastCalledWith({ party_size: 2, name: "Gali", customer_id: CONTACT, phone: "+34 600 111 222" }, KEY);
    // The walk-in's phone is optional, but when it is there it is a real one.
    await expect(actions.walkinAction({ party_size: 2, name: "Gali", customer_id: CONTACT, phone: "600", idempotencyKey: KEY })).rejects.toThrow();
    await expect(
      actions.createBookingAction({ date: "2026-10-23", time: "10:00", contact: { name: "Gali", phone: "+34 600 111 222", customer_id: "gali" }, idempotencyKey: KEY }),
    ).rejects.toThrow();

    // Without the Inbox, a contact is not something to send: refused before asking the API.
    h.backend.reservasCreateBooking.mockClear();
    h.backend.reservasAddWaitlist.mockClear();
    h.backend.reservasWalkin.mockClear();
    h.setClient(["reservas"]);
    expect(
      await actions.createBookingAction({
        date: "2026-10-23",
        time: "10:00",
        contact: { name: "Gali", phone: "+34 600 111 222", customer_id: CONTACT },
        idempotencyKey: KEY,
      }),
    ).toEqual(forbidden);
    expect(
      await actions.addWaitlistAction({ name: "Gali", phone: "+34 600 111 222", service_id: SERVICE, staff_id: null, date: null, until: null, customer_id: CONTACT, idempotencyKey: KEY }),
    ).toEqual(forbidden);
    expect(await actions.walkinAction({ party_size: 2, name: "Gali", customer_id: CONTACT, idempotencyKey: KEY })).toEqual(forbidden);
    expect(h.backend.reservasCreateBooking).not.toHaveBeenCalled();
    expect(h.backend.reservasAddWaitlist).not.toHaveBeenCalled();
    expect(h.backend.reservasWalkin).not.toHaveBeenCalled();
    // Without a contact, Reservas alone books as it always did.
    await actions.walkinAction({ party_size: 2, name: null, idempotencyKey: KEY });
    expect(h.backend.reservasWalkin).toHaveBeenCalledWith({ party_size: 2, name: null }, KEY);
  });

  it("deny a client without Reservas and a partner member, without calling the backend", async () => {
    h.backend.reservasBooking.mockClear();
    h.backend.reservasCreateBooking.mockClear();
    h.setClient(["panel", "inbox", "usage"]);
    expect(await actions.bookingDetailAction({ id: ID })).toEqual(forbidden);
    h.setRole("owner");
    expect(await actions.bookingDetailAction({ id: ID })).toEqual(forbidden);
    expect(
      await actions.createBookingAction({
        date: "2026-10-23",
        time: "10:00",
        party_size: 2,
        contact: { name: "Ana", phone: "+56 9 1111 2222" },
        idempotencyKey: KEY,
      }),
    ).toEqual(forbidden);
    expect(h.backend.reservasBooking).not.toHaveBeenCalled();
    expect(h.backend.reservasCreateBooking).not.toHaveBeenCalled();
  });

  it("spec 082 (1.1, 1.2): reservasScreenAction reads the screen of a URL again, the same read as the page", async () => {
    h.backend.reservasSettings.mockClear();
    h.setClient(["panel", "inbox"]);
    const screen = { tab: "waitlist", view: "list", period: "week", date: "2026-10-22", staff: STAFF };
    expect(await actions.reservasScreenAction(screen)).toEqual(forbidden);
    expect(h.backend.reservasSettings).not.toHaveBeenCalled();
    h.setClient(["reservas"]);
    // Without the settings there is no mode: the read says so (data null) and keeps the URL.
    h.backend.reservasSettings.mockRejectedValue(new Error("down"));
    const r = await actions.reservasScreenAction(screen);
    expect(r).toMatchObject({ ok: true, data: { url: screen, data: null, errors: [], booking: null } });
    expect(h.backend.reservasSettings).toHaveBeenCalledTimes(1);
    // Only the screen's own shape: no booking to open, no free-form query.
    await expect(actions.reservasScreenAction({ ...screen, tab: "bookings" })).rejects.toThrow();
    await expect(actions.reservasScreenAction({ ...screen, date: "22/10/2026" })).rejects.toThrow();
    await expect(actions.reservasScreenAction({ ...screen, staff: "not-a-uuid" })).rejects.toThrow();
  });

  it("spec 086 (UI-3, 6.1 y 6.2): without a session it is a 401 session_expired; without Reservas, the usual 403", async () => {
    const screen = { tab: "agenda", view: "grid", period: "day", date: "2026-10-22", staff: null };
    h.backend.reservasSettings.mockClear();
    h.backend.reservasBooking.mockClear();
    h.setClient(["reservas"]);
    h.principalModule.resolvePrincipal.mockResolvedValueOnce({ kind: "anonymous" } as never);
    expect(await actions.reservasScreenAction(screen)).toMatchObject({ ok: false, status: 401, code: "session_expired" });
    // Every action of Reservas says the same: the API would answer 401 too.
    h.principalModule.resolvePrincipal.mockResolvedValueOnce({ kind: "anonymous" } as never);
    expect(await actions.bookingDetailAction({ id: ID })).toMatchObject({ ok: false, status: 401, code: "session_expired" });
    // A session without the module, or without a usable membership, is not an expired one.
    for (const kind of ["no-membership", "suspended", "disabled"]) {
      h.principalModule.resolvePrincipal.mockResolvedValueOnce({ kind } as never);
      expect(await actions.reservasScreenAction(screen)).toEqual(forbidden);
    }
    h.setClient(["panel", "inbox"]);
    expect(await actions.reservasScreenAction(screen)).toEqual(forbidden);
    h.setRole("owner");
    expect(await actions.reservasScreenAction(screen)).toEqual(forbidden);
    expect(h.backend.reservasSettings).not.toHaveBeenCalled();
    expect(h.backend.reservasBooking).not.toHaveBeenCalled();
  });

  it("revisión UI-2: without a date the re-read is the business's today; with one it stays on it", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      // 02:00 UTC on the 24th is still 23:00 on the 23rd in Santiago: «today» is the business's.
      vi.setSystemTime(new Date("2026-10-24T02:00:00Z"));
      h.setClient(["reservas"]);
      h.backend.reservasSettings.mockResolvedValue(servicesSettings());
      const screen = { tab: "agenda", view: "grid", period: "day", staff: null };
      expect(await actions.reservasScreenAction({ ...screen, date: null })).toMatchObject({
        ok: true,
        data: { url: { ...screen, date: "2026-10-23" }, followsToday: true },
      });
      expect(await actions.reservasScreenAction({ ...screen, date: "2026-10-22" })).toMatchObject({
        ok: true,
        data: { url: { ...screen, date: "2026-10-22" }, followsToday: false },
      });
    } finally {
      vi.useRealTimers();
    }
  });

  it("validates before asking: no write leaves without its key, a name, a real day", async () => {
    h.setClient(["reservas"]);
    await expect(
      actions.createBookingAction({ date: "2026-10-23", time: "10:00", contact: { name: "Ana", phone: "+56 9 1111 2222" } }),
    ).rejects.toThrow();
    await expect(
      actions.createBookingAction({ date: "2026-10-23", time: "10:00", contact: { name: "   ", phone: "+56 9 1111 2222" }, idempotencyKey: KEY }),
    ).rejects.toThrow();
    await expect(
      actions.createBookingAction({ date: "23/10/2026", time: "10:00", contact: { name: "Ana", phone: "+56 9 1111 2222" }, idempotencyKey: KEY }),
    ).rejects.toThrow();
    await expect(actions.moveBookingAction({ id: ID, notify: true })).rejects.toThrow();
    await expect(actions.bookingDetailAction({ id: "not-a-uuid" })).rejects.toThrow();
    await expect(
      actions.createBlockAction({ date: "2026-10-24", from: "22:00", until: "20:00", label: "x", idempotencyKey: KEY }),
    ).rejects.toThrow();
  });
});

/** Spec 100 (contract center-calendar.md): what goes out to the API for the all-bookings calendar. */
describe("reservasApi: the all-bookings calendar", () => {
  it("routes under /console/lite/reservas/center-calendar, «Ir a Google» without `share`", async () => {
    const { reservasApi } = await import("@/lib/backend/reservas");
    const call = vi.fn(async () => null);
    const api = reservasApi(call as never);
    const at = "/console/lite/reservas/center-calendar";
    await api.reservasConnectCenterCalendar();
    expect(call).toHaveBeenLastCalledWith(`${at}/connect`, { method: "POST", body: {} });
    await api.reservasCenterCalendarLink();
    expect(call).toHaveBeenLastCalledWith(`${at}/link`, { method: "POST" });
    await api.reservasRevokeCenterCalendarLink();
    expect(call).toHaveBeenLastCalledWith(`${at}/link`, { method: "DELETE" });
    await api.reservasRefreshCenterCalendar();
    expect(call).toHaveBeenLastCalledWith(`${at}/refresh`, { method: "POST" });
    await api.reservasCenterCalendars();
    expect(call).toHaveBeenLastCalledWith(`${at}/calendars`);
    await api.reservasSetCenterCalendar("reservas@group");
    expect(call).toHaveBeenLastCalledWith(at, { method: "PUT", body: { calendar_id: "reservas@group" } });
    await api.reservasSetCenterCalendar(null);
    expect(call).toHaveBeenLastCalledWith(at, { method: "PUT", body: { calendar_id: null } });
  });
});
