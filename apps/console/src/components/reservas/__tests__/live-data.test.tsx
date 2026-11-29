/**
 * Spec 082 (Historia 1): la agenda y la ficha leen de una sola fuente (React
 * Query), que se relee tras cada escritura y con cada aviso
 * `reservations.changed` de la línea en vivo.
 *
 * - 1.1: tras una escritura, la agenda relee por `reservasScreenAction` y pinta
 *   lo que trae.
 * - 1.7: un aviso relee la agenda; una ráfaga es una sola relectura.
 * - 1.2 y 1.3: la ficha y la agenda leen de la misma raíz; mientras se guarda
 *   «No asistió», los botones están ocupados y un segundo clic no manda otra orden.
 *
 * Spec 086 (UI-3): una relectura que falla porque la sesión caducó lleva a
 * iniciar sesión y vuelve a la misma Reservas (6.1); una que falla porque ya no
 * hay acceso lo dice y deja de enseñar los datos (6.2).
 */
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FakeEventSource } from "@/components/inbox/__tests__/view-harness";

import type { ReservasData } from "../context";
import { BARBA, MARCOS, TODAY, booking, detail, service, servicesSettings, staff } from "../model/__tests__/fixtures";
import { ViewRef, a, renderView, resetMocks, router, screenRead, url } from "./harness";

vi.mock("@/app/(console)/reservas/actions", async () => (await import("./harness")).a);
vi.mock("@/app/(console)/reservas/templates-actions", async () => (await import("./harness")).a);
vi.mock("next/navigation", async () => (await import("./harness")).navigation);
vi.mock("sonner", async () => (await import("./toasts")).sonner);
ViewRef.current = (await import("../reservas-view")).ReservasView;

const LATER = "2026-10-22T19:41:00Z";
const ANA = booking({ local: { date: TODAY, start: "10:00", end: "10:45" }, contact: { name: "Ana Pérez", phone: "+56911112222", conversation_id: null } });
const PEDRO = booking({
  id: "00000000-0000-4000-8000-00000000b002",
  local: { date: TODAY, start: "17:30", end: "18:15" },
  status: "pending",
  contact: { name: "Pedro Soto", phone: null, conversation_id: null },
});
/** What the agent booked meanwhile: only a re-read brings it. */
const RITA = booking({
  id: "00000000-0000-4000-8000-00000000b003",
  local: { date: TODAY, start: "18:30", end: "19:15" },
  origin: "agent",
  contact: { name: "Rita Mora", phone: "+56933334444", conversation_id: null },
});

function data(items = [ANA, PEDRO]): ReservasData {
  return {
    settings: servicesSettings(),
    staff: [staff(), staff({ id: MARCOS, name: "Marcos Ibáñez", position: 2 })],
    services: [service(), service({ id: BARBA, name: "Barba", duration_minutes: 30, price: { kind: "none" } })],
    bookings: { items, closed_days: [], truncated: false },
    occupancy: null,
    blocks: null,
    waitlist: { enabled: true, items: [] },
    offers: null,
  };
}

/** `hidden`: with a booking's panel open (modal), the agenda behind it is still painted. */
const rita = () => screen.queryByRole("button", { name: /Rita Mora · Corte y barba/, hidden: true });

beforeEach(() => {
  resetMocks();
  FakeEventSource.last = null;
  vi.stubGlobal("EventSource", FakeEventSource);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("Reservas · una sola fuente que se relee (spec 082)", () => {
  it("tras una escritura, la agenda relee por la acción y pinta lo que trae (1.1)", async () => {
    a.bookingDetailAction.mockResolvedValue({ ok: true, data: detail({ ...PEDRO, allowed: ["confirm"] }) });
    a.bookingTransitionAction.mockResolvedValue({ ok: true, data: { ...PEDRO, status: "confirmed" } });
    a.reservasScreenAction.mockResolvedValue(screenRead(data([ANA, { ...PEDRO, status: "confirmed" }, RITA]), LATER));
    renderView(data());
    expect(rita()).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Pedro Soto · Corte y barba · Sin confirmar/ }));
    const sheet = await screen.findByRole("dialog", { name: "Reserva de Pedro Soto" });
    await userEvent.click(await within(sheet).findByRole("button", { name: "Marcar confirmada" }));
    await waitFor(() => expect(a.reservasScreenAction).toHaveBeenCalledWith(url()));
    await waitFor(() => expect(rita()).toBeInTheDocument());
  });

  it("un reservations.changed relee la agenda sin esperar al sondeo (1.7)", async () => {
    a.reservasScreenAction.mockResolvedValue(screenRead(data([ANA, PEDRO, RITA]), LATER));
    renderView(data(), { live: true });
    expect(a.reservasScreenAction).not.toHaveBeenCalled();
    act(() => FakeEventSource.last!.emit("reservations.changed", { event: "reservations.changed", at: LATER }));
    await waitFor(() => expect(rita()).toBeInTheDocument());
    expect(a.reservasScreenAction).toHaveBeenCalledTimes(1);
  });

  it("una ráfaga de avisos es una sola relectura (1.7)", async () => {
    vi.useFakeTimers();
    a.reservasScreenAction.mockResolvedValue(screenRead(data([ANA, PEDRO, RITA]), LATER));
    renderView(data(), { live: true });
    act(() => {
      for (let i = 0; i < 5; i++) FakeEventSource.last!.emit("reservations.changed", { event: "reservations.changed", at: LATER });
    });
    await act(async () => void (await vi.advanceTimersByTimeAsync(2_000)));
    expect(a.reservasScreenAction).toHaveBeenCalledTimes(1);
    expect(rita()).toBeInTheDocument();
  });

  it("la ficha relee con la agenda: un aviso la pone al día también (1.2)", async () => {
    a.bookingDetailAction
      .mockResolvedValueOnce({ ok: true, data: detail({ ...PEDRO, allowed: ["confirm"] }) })
      .mockResolvedValue({ ok: true, data: detail({ ...PEDRO, status: "cancelled", allowed: [] }) });
    a.reservasScreenAction.mockResolvedValue(screenRead(data([ANA]), LATER));
    renderView(data(), { live: true });
    await userEvent.click(screen.getByRole("button", { name: /Pedro Soto · Corte y barba · Sin confirmar/ }));
    const sheet = await screen.findByRole("dialog", { name: "Reserva de Pedro Soto" });
    expect(await within(sheet).findByRole("button", { name: "Marcar confirmada" })).toBeInTheDocument();
    act(() => FakeEventSource.last!.emit("reservations.changed", { event: "reservations.changed", at: LATER }));
    await waitFor(() => expect(within(sheet).queryByRole("button", { name: "Marcar confirmada" })).toBeNull());
    expect(a.bookingDetailAction).toHaveBeenCalledTimes(2);
  });

  it("mientras se guarda «No asistió», los botones están ocupados y un segundo clic no manda otra orden (1.3)", async () => {
    const past = { ...ANA, status: "confirmed" as const };
    a.bookingDetailAction
      .mockResolvedValueOnce({ ok: true, data: detail({ ...past, allowed: ["arrive", "noshow"] }) })
      .mockResolvedValue({ ok: true, data: detail({ ...past, status: "noshow", allowed: ["undo"] }) });
    let answer: (v: unknown) => void = () => undefined;
    a.bookingTransitionAction.mockImplementation(() => new Promise((r) => (answer = r)));
    renderView(data([past]));
    await userEvent.click(screen.getByRole("button", { name: /Ana Pérez · Corte y barba/ }));
    const sheet = await screen.findByRole("dialog", { name: "Reserva de Ana Pérez" });
    const noshow = await within(sheet).findByRole("button", { name: "No asistió" });
    fireEvent.click(noshow);
    fireEvent.click(noshow);
    expect(a.bookingTransitionAction).toHaveBeenCalledTimes(1);
    expect(noshow).toHaveAttribute("aria-busy", "true");
    expect(noshow).toBeDisabled();
    expect(within(sheet).getByRole("button", { name: "Llegó" })).toBeDisabled();
    // The answer comes, and the panel stays busy until the booking is read again.
    await act(async () => answer({ ok: true, data: { ...past, status: "noshow" } }));
    await waitFor(() => expect(within(sheet).getByRole("button", { name: "Deshacer" })).toBeEnabled());
    expect(a.bookingTransitionAction).toHaveBeenCalledTimes(1);
  });
});

describe("Reservas · la sesión caduca o se pierde el acceso (spec 086, UI-3)", () => {
  const changed = () => act(() => FakeEventSource.last!.emit("reservations.changed", { event: "reservations.changed", at: LATER }));
  const ana = () => screen.queryByRole("button", { name: /Ana Pérez · Corte y barba/, hidden: true });
  afterEach(() => window.history.replaceState(null, "", "/"));

  it("con la sesión caducada, una relectura lleva a iniciar sesión y vuelve a esta misma Reservas (6.1)", async () => {
    window.history.replaceState(null, "", "/reservas?tab=agenda&view=list&date=2026-10-22");
    a.reservasScreenAction.mockResolvedValue({ ok: false, status: 401, message: "unauthenticated", code: "session_expired" });
    renderView(data(), { live: true });
    changed();
    await waitFor(() => expect(router.replace).toHaveBeenCalledTimes(1));
    const to = new URL(String(router.replace.mock.calls[0]![0]), "https://console.test");
    expect(to.pathname).toBe("/login");
    // The whole address, query included: the login page sends the person back to it.
    expect(to.searchParams.get("from")).toBe("/reservas?tab=agenda&view=list&date=2026-10-22");
    expect([...to.searchParams.keys()]).toEqual(["from"]);
  });

  it("con algo abierto, la sesión caducada no saca de la pantalla: lo dice, con un enlace para volver, y al cerrar lleva a iniciar sesión (6.1)", async () => {
    window.history.replaceState(null, "", "/reservas?tab=agenda&view=list&date=2026-10-22");
    a.serviceSlotsAction.mockResolvedValue({ ok: true, data: { date: TODAY, closed: false, slots: [] } });
    a.reservasScreenAction.mockResolvedValue({ ok: false, status: 401, message: "unauthenticated", code: "session_expired" });
    renderView(data(), { live: true });
    await userEvent.click(screen.getByRole("button", { name: "Nueva reserva" }));
    const dialog = await screen.findByRole("dialog", { name: "Nueva reserva" });
    await userEvent.type(within(dialog).getByRole("combobox", { name: /Cliente/ }), "Rosa");
    changed();
    // Said inside the dialog, where the person is (the page behind is out of reach while it is open)…
    const note = await within(dialog).findByRole("alert");
    expect(note).toHaveTextContent("Tu sesión caducó. Vuelve a iniciar sesión.");
    const link = within(note).getByRole("link", { name: "Iniciar sesión" });
    // …and on the page, for what stays once it closes.
    expect(screen.getByText("Tu sesión caducó")).toBeInTheDocument();
    const to = new URL(link.getAttribute("href")!, "https://console.test");
    expect(to.pathname).toBe("/login");
    expect(to.searchParams.get("from")).toBe("/reservas?tab=agenda&view=list&date=2026-10-22");
    expect(router.replace).not.toHaveBeenCalled();
    expect(within(screen.getByRole("dialog", { name: "Nueva reserva" })).getByRole("combobox", { name: /Cliente/ })).toHaveValue("Rosa");
    // Closed what was open: nothing left to lose, so it goes to sign in as before.
    // (Spec 086: the first Escape closes the list of contacts the name opened.)
    await userEvent.keyboard("{Escape}");
    await userEvent.keyboard("{Escape}");
    await userEvent.click(await screen.findByRole("button", { name: "Descartar" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledTimes(1));
    const after = new URL(String(router.replace.mock.calls[0]![0]), "https://console.test");
    expect(after.searchParams.get("from")).toBe("/reservas?tab=agenda&view=list&date=2026-10-22");
  });

  it("un 401 que no es «session_expired» no lleva a iniciar sesión: queda como una relectura que falló (6.1)", async () => {
    a.reservasScreenAction.mockResolvedValue({ ok: false, status: 401, message: "unauthenticated" });
    renderView(data(), { live: true });
    changed();
    // The positive signal that the failed read arrived: the screen says it may be old.
    expect((await screen.findAllByText("Puede que esto no esté al día.")).length).toBeGreaterThan(0);
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("al quedarse sin acceso, el foco va al título del aviso, no se cae al cuerpo (WCAG 2.4.3)", async () => {
    a.reservasScreenAction.mockResolvedValue({ ok: false, status: 403, message: "forbidden" });
    renderView(data(), { live: true });
    changed();
    const title = await screen.findByRole("heading", { name: "Ya no tienes acceso a Reservas" });
    await waitFor(() => expect(title).toHaveFocus());
  });

  it("sin acceso a Reservas, cambia los datos por un aviso claro, sin el de datos viejos (6.2)", async () => {
    a.reservasScreenAction.mockResolvedValue({ ok: false, status: 403, message: "forbidden" });
    renderView(data(), { live: true });
    expect(ana()).toBeInTheDocument();
    changed();
    expect(await screen.findByText("Ya no tienes acceso a Reservas")).toBeInTheDocument();
    expect(ana()).toBeNull();
    expect(screen.queryByText("Puede que esto no esté al día.")).toBeNull();
    expect(router.replace).not.toHaveBeenCalled();
  });
});
