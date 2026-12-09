import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";
import { t as translate } from "@/i18n/messages";
import type { AgentChannels } from "@/lib/backend/channel-config-types";
import type { WhatsAppSignupResult } from "@/lib/backend/channels";

import { CH, HISTORY, LINK, RECEPCION, REF, channels, fail, ok, page } from "./channel-fixtures";

const toast = vi.hoisted(() => Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), warning: vi.fn() }));
const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }));
const sdk = vi.hoisted(() => ({ loginWithMeta: vi.fn(), whatsappSignupAction: vi.fn(), loginForCode: vi.fn(), metaSocialConnectAction: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
vi.mock("next/navigation", () => ({ usePathname: () => "/", useRouter: () => router }));
vi.mock("@/app/(console)/clients/[ref]/agents/channel-actions", () => ({}));
vi.mock("@/app/(console)/clients/[ref]/channels/actions", () => ({
  whatsappSignupAction: sdk.whatsappSignupAction,
  listCatalogsAction: vi.fn(),
  listTemplatesAction: vi.fn(async () => ({ ok: true, data: { items: [], approved: 0, rejected: 0, pending: 0 } })),
  metaSocialConnectAction: sdk.metaSocialConnectAction,
  metaSocialCompleteAction: vi.fn(),
}));
vi.mock("@/lib/meta-fb-sdk", () => ({
  loginWithMeta: sdk.loginWithMeta,
  loginForCode: sdk.loginForCode,
  SignupError: class extends Error {
    constructor(public readonly code: string) {
      super(code);
    }
  },
}));

const { AgentChannelsPanel } = await import("../agent-channels");
const { ChannelConfigPage } = await import("../channel-page");
const { runWhatsAppSignup } = await import("@/components/channels/whatsapp-connect");
type Actions = NonNullable<React.ComponentProps<typeof AgentChannelsPanel>["actions"]>;

/**
 * Spec 047 (`evidence/prototipo/agente.md` §7, §10.1, §10.2 y hueco H4) — la
 * pestaña Canales del agente como el prototipo aprobado: sin canales, el
 * asistente de cuatro pasos y la rejilla (WhatsApp conectable, el resto
 * «Próximamente» o «Pendiente»); «Conectar WhatsApp» con Coexistencia
 * (recomendado) o Cloud API, que abre el alta de Meta que ya tiene la consola
 * con ese modo; «Compartir un enlace» con el enlace del dueño; con canales, la
 * lista con el logo de WhatsApp y «Añadir otro canal». El logo de WhatsApp
 * también en la cabecera de la página del canal.
 */

const META = { appId: "123", graphVersion: "v22.0", configIdCloudApi: "cfg-cloud", configIdCoexistence: "cfg-coex" };
const CH3 = "44444444-4444-4444-8444-444444444443";
const t = (key: Parameters<typeof translate>[1], vars?: Record<string, string | number>) => translate("es", key, vars);

const SIGNED: WhatsAppSignupResult = {
  status: "connected",
  channel_id: CH3,
  display_phone_number: "+34 600 11 22 33",
  mode: "cloud_api",
  used_channels: 1,
  max_channels: 3,
} as WhatsAppSignupResult;

const empty = (over: Partial<AgentChannels> = {}): AgentChannels => ({ channels: [], pending_link: null, ...over });
const fresh = page({
  id: CH3,
  identifier: "+34 600 11 22 33",
  visible_state: { code: "unconfigured", tone: "muted", reason: null },
  config: { ...page().config, audience: { mode: "unset", test_numbers: [], exceptions: [] }, escalation: { recipients: [], summary: true } },
});

function panel(
  data: AgentChannels = empty(),
  over: Partial<Actions> = {},
  { canWrite = true, pages = {} as React.ComponentProps<typeof AgentChannelsPanel>["pages"], meta = META as typeof META | null } = {},
) {
  const actions: Actions = {
    reload: vi.fn(async () => ok(empty())),
    menu: { move: vi.fn(), pause: vi.fn(), resume: vi.fn(), disconnect: vi.fn() },
    ownerLink: {
      create: vi.fn(async ({ mode }) => ok({ id: LINK, url: "https://consola.auphere.com/connect/whatsapp/tok_abc", mode, expires_at: "2026-11-03T10:00:00Z" })),
      revoke: vi.fn(async () => ok(null)),
    },
    connect: {
      signup: vi.fn(async () => ({ ok: true as const, data: SIGNED })),
      move: vi.fn(async () => ok(fresh)),
      catalogs: vi.fn(async () => fail(409, "not_connected")),
    },
    ...over,
  };
  const view = render(
    <LocaleProvider locale="es">
      <AgentChannelsPanel refId={REF} agentId={RECEPCION} channels={data} pages={pages} canWrite={canWrite} clientName="Barbería Cultor" meta={meta} actions={actions} />
    </LocaleProvider>,
  );
  return { ...view, actions };
}

const steps = () => within(screen.getByRole("list", { name: "Pasos", hidden: true })).getAllByRole("listitem", { hidden: true });
const grid = () => screen.getByRole("list", { name: "Canales" });

beforeEach(() => {
  toast.success.mockClear();
  toast.warning.mockClear();
  toast.error.mockClear();
  router.push.mockClear();
});

describe("sin canales: el asistente (§7.1)", () => {
  it("cuatro pasos, el primero en curso, y la rejilla de canales con Meta primero", async () => {
    const { container } = panel();
    expect(steps().map((li) => li.querySelector("[data-slot=step-title]")?.textContent)).toEqual(["Elegir canal", "Conectar", "Configurar el canal", "¡Listo!"]);
    expect(steps()[0]).toHaveAttribute("aria-current", "step");
    expect(within(steps()[0]!).getByText("Por dónde escribirán los clientes de este negocio.")).toBeVisible();
    expect(screen.getByRole("heading", { level: 2, name: "Elige un canal" })).toBeVisible();
    expect(screen.getByText(/Los de Meta van primero\. Un agente puede tener varios números o cuentas del mismo canal\./)).toBeVisible();

    const cards = within(grid()).getAllByRole("listitem");
    expect(cards.map((c) => c.querySelector("[data-slot=channel-name]")?.textContent)).toEqual(["WhatsApp", "Messenger", "Instagram", "Threads", "TikTok", "Telegram", "X"]);
    expect(cards.map((c) => c.querySelector("[data-slot=brand-logo]")?.getAttribute("data-brand"))).toEqual(["whatsapp", "messenger", "instagram", "threads", "tiktok", "telegram", "x"]);
    expect(cards.map((c) => within(c).queryByText("Meta") !== null)).toEqual([true, true, true, true, false, false, false]);

    // Solo WhatsApp se conecta: es el único botón, con «Conectar →».
    const whatsapp = within(grid()).getByRole("button", { name: "Conectar WhatsApp" });
    expect(within(grid()).getAllByRole("button")).toHaveLength(1);
    expect(within(whatsapp).getByText("Atiende a los clientes en su número de WhatsApp Business, por la API de Meta.")).toBeVisible();
    expect(within(whatsapp).getByText("Coexistencia (el negocio sigue con su app) o Cloud API (el número pasa entero a Auphere).")).toBeVisible();
    expect(within(whatsapp).getByText("Conectar")).toBeVisible();

    // El resto no es un botón: apagado, con su insignia y sin «Conectar».
    for (const [i, badge] of [[1, "Próximamente"], [2, "Próximamente"], [3, "Próximamente"], [4, "Pendiente"], [5, "Próximamente"], [6, "Próximamente"]] as const) {
      const card = cards[i]!.firstElementChild as HTMLElement;
      expect(card).toHaveAttribute("aria-disabled", "true");
      expect(within(card).getByText(badge)).toBeVisible();
      expect(within(card).queryByText(/Conectar/)).toBeNull();
    }
    expect(within(cards[4]!).getByText("Pendiente de la aprobación de TikTok.")).toBeVisible();
    // El prototipo lleva una nota interna en Instagram que no se copia.
    expect(grid().textContent).not.toMatch(/ADR|spec/i);
    expect(await axeViolations(container)).toEqual([]);
  });

  it("quien solo lee no ve el asistente: el agente aún no tiene números", () => {
    panel(empty(), {}, { canWrite: false });
    expect(screen.queryByRole("heading", { name: "Elige un canal" })).toBeNull();
    expect(screen.getByText("Este agente aún no tiene ningún canal.")).toBeVisible();
  });
});

describe("Conectar WhatsApp (§10.1)", () => {
  it("WhatsApp abre el modal: Coexistencia recomendada, Cloud API y compartir un enlace, en el paso 2", async () => {
    const user = userEvent.setup();
    const { baseElement } = panel();
    await user.click(screen.getByRole("button", { name: "Conectar WhatsApp" }));
    const dialog = await screen.findByRole("dialog", { name: "Conectar WhatsApp" });
    expect(within(dialog).getByText("Elige cómo se conecta el número de Barbería Cultor. Al continuar se abre la ventana de Meta.")).toBeVisible();
    const modes = within(dialog).getByRole("group", { name: "Modo de conexión" });
    expect(within(modes).getByRole("radio", { name: /^Coexistencia/ })).toBeChecked();
    expect(within(modes).getByText("Recomendado")).toBeVisible();
    expect(within(modes).getByText(/Mantener la app WhatsApp Business\. El equipo sigue respondiendo desde el móvil/)).toBeVisible();
    expect(within(modes).getByRole("radio", { name: /^Cloud API/ })).not.toBeChecked();
    expect(within(modes).getByText(/Número nuevo o migrado\. Si el número está en la app WhatsApp Business, deja de funcionar allí\./)).toBeVisible();
    expect(within(dialog).getByText("¿No tienes la cuenta de Meta del negocio?")).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Compartir un enlace" })).toBeVisible();
    expect(within(dialog).getByText("Se abre una ventana nueva")).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Cancelar" })).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Conectar" })).toBeEnabled();
    expect(steps()[1]).toHaveAttribute("aria-current", "step");
    expect(steps()[0]!.querySelector("[data-slot=step-done]")).not.toBeNull();
    expect(await axeViolations(baseElement)).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(steps()[0]).toHaveAttribute("aria-current", "step");
  });

  it("«Conectar» abre Meta con el modo elegido, el velo espera y el número queda en este agente", async () => {
    const user = userEvent.setup();
    let finish: (v: { ok: true; data: WhatsAppSignupResult }) => void = () => {};
    const signup = vi.fn(() => new Promise<{ ok: true; data: WhatsAppSignupResult }>((resolve) => (finish = resolve)));
    const { actions } = panel(empty(), { connect: { signup, move: vi.fn(async () => ok(fresh)), catalogs: vi.fn(async () => fail(409)) } });
    await user.click(screen.getByRole("button", { name: "Conectar WhatsApp" }));
    const dialog = await screen.findByRole("dialog", { name: "Conectar WhatsApp" });
    await user.click(within(dialog).getByRole("radio", { name: /^Cloud API/ }));
    await user.click(within(dialog).getByRole("button", { name: "Conectar" }));
    expect(signup).toHaveBeenCalledWith(expect.objectContaining({ refId: REF, mode: "cloud_api", meta: META }));
    const veil = await screen.findByRole("dialog", { name: "Continúa en la ventana de Meta" });
    expect(within(veil).getByText(/administra Barbería Cultor, elige la cuenta de WhatsApp Business y confirma el número con el código/)).toBeVisible();
    expect(veil.querySelector("[data-brand=whatsapp]")).not.toBeNull();
    finish({ ok: true, data: SIGNED });
    // El alta de la consola deja el número en el cliente: se pasa a este agente.
    await waitFor(() => expect(actions.connect!.move).toHaveBeenCalledWith({ ref: REF, channel: CH3, to: RECEPCION }));
    expect(await screen.findByText("+34 600 11 22 33")).toBeVisible();
    await waitFor(() => expect(router.push).toHaveBeenCalledWith(`/clients/${REF}/agents/${RECEPCION}?canal=${CH3}`));
    expect(toast.success).toHaveBeenCalledWith("WhatsApp conectado. Configura el canal para que empiece a responder.");
    expect(screen.queryByRole("dialog", { name: "Continúa en la ventana de Meta" })).toBeNull();
  });

  it("si el número ya es de este agente (el principal), no lo pasa", async () => {
    const user = userEvent.setup();
    const reload = vi.fn(async () => ok(empty({ channels: [{ id: CH3, type: "whatsapp", identifier: "+34 600 11 22 33", visible_state: fresh.visible_state }] })));
    const { actions } = panel(empty(), { reload });
    await user.click(screen.getByRole("button", { name: "Conectar WhatsApp" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Conectar" }));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith(`/clients/${REF}/agents/${RECEPCION}?canal=${CH3}`));
    expect(actions.connect!.signup).toHaveBeenCalledWith(expect.objectContaining({ mode: "coexistence" }));
    expect(actions.connect!.move).not.toHaveBeenCalled();
  });

  it("si no se puede pasar a este agente (sin guardar), lo dice y no lleva a ninguna parte", async () => {
    const user = userEvent.setup();
    panel(empty(), { connect: { signup: vi.fn(async () => ({ ok: true as const, data: SIGNED })), move: vi.fn(async () => fail(422, "unknown_target_agent")), catalogs: vi.fn() } });
    await user.click(screen.getByRole("button", { name: "Conectar WhatsApp" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Conectar" }));
    await waitFor(() =>
      expect(toast.warning).toHaveBeenCalledWith(
        "+34 600 11 22 33 conectado. Por ahora lo atiende el agente principal. Cuando este agente esté guardado, pásalo aquí desde el ⋯ del número.",
      ),
    );
    expect(router.push).not.toHaveBeenCalled();
  });

  it("el velo dice por qué no se conectó y deja intentarlo de nuevo (§10.2)", async () => {
    const user = userEvent.setup();
    const signup = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, code: "number_in_use", text: "Ese número ya está conectado en otro cliente. Nada ha cambiado." })
      .mockResolvedValueOnce({ ok: false, code: "cancelled", text: "La conexión se canceló antes de terminar." });
    const { baseElement } = panel(empty(), { connect: { signup, move: vi.fn(), catalogs: vi.fn() } });
    await user.click(screen.getByRole("button", { name: "Conectar WhatsApp" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Conectar" }));
    const inUse = await screen.findByRole("dialog", { name: "Ese número ya está conectado en otra cuenta" });
    expect(within(inUse).getByText("Ese número ya está conectado en otro cliente. Nada ha cambiado.")).toBeVisible();
    expect(await axeViolations(baseElement)).toEqual([]);
    await user.click(within(inUse).getByRole("button", { name: "Intentar de nuevo" }));
    expect(signup).toHaveBeenCalledTimes(2);
    // «Intentar de nuevo» se fue con el foco dentro: el foco sigue en el velo.
    await waitFor(() => expect(document.querySelector("[data-slot=meta-veil]")?.contains(document.activeElement)).toBe(true));
    expect(signup).toHaveBeenLastCalledWith(expect.objectContaining({ mode: "coexistence" }));
    const closed = await screen.findByRole("dialog", { name: "Se cerró la ventana de Meta" });
    expect(within(closed).getByText("No se conectó nada. Puedes volver a intentarlo cuando quieras.")).toBeVisible();
    await user.click(within(closed).getByRole("button", { name: "Cerrar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("si la ventana de Meta se cerró, el velo también se cierra con la ×", async () => {
    const user = userEvent.setup();
    const signup = vi.fn(async () => ({ ok: false as const, code: "cancelled", text: "Se cerró la ventana de Meta." }));
    panel(empty(), { connect: { signup, move: vi.fn(), catalogs: vi.fn() } });
    await user.click(screen.getByRole("button", { name: "Conectar WhatsApp" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Conectar" }));
    const closed = await screen.findByRole("dialog", { name: "Se cerró la ventana de Meta" });
    // La × de Lucide del diálogo de @nexus/ui, además de «Cerrar».
    expect(within(closed).getByRole("button", { name: "Cerrar" })).toBeInTheDocument();
    await user.click(closed.querySelector("[data-slot=dialog-close]") as HTMLElement);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("«Compartir un enlace» crea el enlace del dueño en ese modo y deja la tarjeta del enlace pendiente (§7.3)", async () => {
    const user = userEvent.setup();
    const { actions } = panel();
    await user.click(screen.getByRole("button", { name: "Conectar WhatsApp" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("radio", { name: /^Cloud API/ }));
    await user.click(screen.getByRole("button", { name: "Compartir un enlace" }));
    const dialog = await screen.findByRole("dialog", { name: "Enlace para el cliente" });
    expect(within(dialog).getByRole("radio", { name: /Es un número que no usa la app/ })).toBeChecked();
    await user.click(within(dialog).getByRole("button", { name: "Atrás" }));
    expect(await screen.findByRole("dialog", { name: "Conectar WhatsApp" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Compartir un enlace" }));
    await user.click(within(await screen.findByRole("dialog", { name: "Enlace para el cliente" })).getByRole("button", { name: "Crear enlace" }));
    expect(actions.ownerLink!.create).toHaveBeenCalledWith({ ref: REF, agent: RECEPCION, mode: "cloud_api" });
    expect(screen.getByRole("textbox", { name: "Enlace para el dueño" })).toHaveValue("https://consola.auphere.com/connect/whatsapp/tok_abc");
    expect(screen.queryByRole("button", { name: "Atrás" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Listo, ya lo compartí" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    const card = screen.getByRole("region", { name: "Enlace enviado al cliente · WhatsApp" });
    expect(card.querySelector("[data-brand=whatsapp]")).not.toBeNull();
    expect(within(card).getByText("Enlace pendiente · número sin la app")).toBeVisible();
    expect(within(card).getByText(/Cuando el cliente termine en Meta, el canal aparece aquí y te avisamos/)).toBeVisible();
  });

  it("con un enlace pendiente, WhatsApp no abre: avisa que hay que revocarlo", async () => {
    const user = userEvent.setup();
    panel(empty({ pending_link: { id: LINK, mode: "coexistence", expires_at: "2026-11-03T10:00:00Z" } }));
    expect(screen.getByRole("region", { name: "Enlace enviado al cliente · WhatsApp" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Conectar WhatsApp" }));
    expect(toast.warning).toHaveBeenCalledWith("Ya hay un enlace pendiente para este canal. Revócalo para empezar otra conexión.");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("al revocar el enlace pendiente, la tarjeta se va", async () => {
    const user = userEvent.setup();
    const { actions } = panel(empty({ pending_link: { id: LINK, mode: "coexistence", expires_at: "2026-11-03T10:00:00Z" } }));
    await user.click(screen.getByRole("button", { name: "Revocar" }));
    await user.click(within(await screen.findByRole("dialog", { name: "¿Revocar el enlace?" })).getByRole("button", { name: "Revocar" }));
    expect(actions.ownerLink!.revoke).toHaveBeenCalledWith({ ref: REF, agent: RECEPCION, link: LINK });
    await waitFor(() => expect(screen.queryByRole("region", { name: "Enlace enviado al cliente · WhatsApp" })).toBeNull());
  });
});

/**
 * Spec 047 (30.4, T101) y spec 049 (7.2, enmienda del 2026-11-26): el velo de
 * la ventana de Meta se puede cancelar, con «Cancelar», Escape o la ×, como en
 * Instagram y Messenger. Lo que Meta devuelva a un intento cancelado no conecta
 * nada. Mientras se canjea el código con la API, no se cancela.
 */
describe("el velo de Meta se puede cancelar (047 30.4; 049 7.2)", () => {
  type Signup = NonNullable<Actions["connect"]>["signup"];
  type Outcome = Awaited<ReturnType<Signup>>;
  type Body = Parameters<Signup>[0];

  /** Un alta que se queda esperando a Meta; `late` es lo que Meta devuelve después. */
  function waiting() {
    const seen: Body[] = [];
    const late: Array<(v: Outcome) => void> = [];
    const signup = vi.fn((body: Body) => {
      seen.push(body);
      return new Promise<Outcome>((resolve) => late.push(resolve));
    });
    return { signup, seen, late };
  }

  async function openVeil(signup: Signup, move = vi.fn(async () => ok(fresh))) {
    const user = userEvent.setup();
    const view = panel(empty(), { connect: { signup, move, catalogs: vi.fn(async () => fail(409)) } });
    await user.click(screen.getByRole("button", { name: "Conectar WhatsApp" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Conectar" }));
    return { user, move, ...view };
  }

  it("mientras Meta está abierto ofrece «Cancelar»; cancelar vuelve a «Elegir canal» y lo que Meta mande tarde no conecta", async () => {
    const { signup, seen, late } = waiting();
    const { user, move, baseElement } = await openVeil(signup);
    const veil = await screen.findByRole("dialog", { name: "Continúa en la ventana de Meta" });
    expect(steps()[1]).toHaveAttribute("aria-current", "step");
    const cancel = within(veil).getByRole("button", { name: "Cancelar" });
    await waitFor(() => expect(cancel).toHaveFocus());
    // La × de Lucide del diálogo, también.
    expect(veil.querySelector("[data-slot=dialog-close]")).not.toBeNull();
    expect(await axeViolations(baseElement)).toEqual([]);

    await user.click(cancel);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(seen[0]!.signal?.aborted).toBe(true);
    expect(steps()[0]).toHaveAttribute("aria-current", "step");

    late[0]!({ ok: true, data: SIGNED });
    await new Promise((r) => setTimeout(r, 0));
    expect(move).not.toHaveBeenCalled();
    expect(toast.success).not.toHaveBeenCalled();
    expect(router.push).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("Escape cancela la espera", async () => {
    const { signup, seen } = waiting();
    const { user } = await openVeil(signup);
    await screen.findByRole("dialog", { name: "Continúa en la ventana de Meta" });
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(seen[0]!.signal?.aborted).toBe(true);
    expect(steps()[0]).toHaveAttribute("aria-current", "step");
  });

  it("la × cancela la espera", async () => {
    const { signup, seen } = waiting();
    const { user } = await openVeil(signup);
    const veil = await screen.findByRole("dialog", { name: "Continúa en la ventana de Meta" });
    await user.click(veil.querySelector("[data-slot=dialog-close]") as HTMLElement);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(seen[0]!.signal?.aborted).toBe(true);
  });

  it("un clic fuera del velo no cancela: quien vuelve a la consola no pierde lo hecho en Meta", async () => {
    const { signup, seen } = waiting();
    const { user } = await openVeil(signup);
    await screen.findByRole("dialog", { name: "Continúa en la ventana de Meta" });
    await user.click(document.querySelector("[data-slot=dialog-overlay]") as HTMLElement);
    expect(screen.getByRole("dialog", { name: "Continúa en la ventana de Meta" })).toBeInTheDocument();
    expect(seen[0]!.signal?.aborted).toBe(false);
  });

  it("intentar de nuevo tras cancelar abre otro intento, y solo cuenta el último", async () => {
    const { signup, seen, late } = waiting();
    const { user, move } = await openVeil(signup);
    await user.click(within(await screen.findByRole("dialog", { name: "Continúa en la ventana de Meta" })).getByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await user.click(screen.getByRole("button", { name: "Conectar WhatsApp" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Conectar" }));
    await screen.findByRole("dialog", { name: "Continúa en la ventana de Meta" });
    expect(seen).toHaveLength(2);
    expect(seen[1]!.signal?.aborted).toBe(false);
    late[0]!({ ok: true, data: { ...SIGNED, channel_id: "old" } as WhatsAppSignupResult });
    late[1]!({ ok: true, data: SIGNED });
    await waitFor(() => expect(move).toHaveBeenCalledWith({ ref: REF, channel: CH3, to: RECEPCION }));
    expect(move).toHaveBeenCalledTimes(1);
  });

  it("mientras se canjea el código con la API no se cancela: «Conectando…», sin «Cancelar» ni ×, y Escape no lo cierra", async () => {
    let finish: (v: Outcome) => void = () => {};
    const signup = vi.fn((body: Body) => {
      body.onMetaDone?.();
      return new Promise<Outcome>((resolve) => (finish = resolve));
    });
    const { user } = await openVeil(signup);
    const veil = await screen.findByRole("dialog", { name: "Conectando…" });
    expect(within(veil).queryByRole("button")).toBeNull();
    // «Cancelar» se fue con el foco dentro: el foco queda en el velo, no en la página.
    await waitFor(() => expect(veil).toHaveFocus());
    await user.keyboard("{Escape}");
    expect(screen.getByRole("dialog", { name: "Conectando…" })).toBeInTheDocument();
    expect(signup.mock.calls[0]![0].signal?.aborted).toBe(false);
    finish({ ok: true, data: SIGNED });
    await waitFor(() => expect(router.push).toHaveBeenCalledWith(`/clients/${REF}/agents/${RECEPCION}?canal=${CH3}`));
  });
});

describe("con canales: la lista (§7.2)", () => {
  it("cada número con el logo de WhatsApp, a quién responde y a quién escala, y «Añadir otro canal» despliega la rejilla", async () => {
    const user = userEvent.setup();
    const { container } = panel(channels(), {}, { pages: { [CH]: page() } });
    const rows = within(screen.getByRole("list", { name: "Canales de este agente" })).getAllByRole("listitem");
    expect(rows.map((r) => r.querySelector("[data-slot=brand-logo]")?.getAttribute("data-brand"))).toEqual(["whatsapp", "whatsapp"]);
    expect(within(rows[0]!).getByText("WhatsApp · responde solo a 1 número de prueba · escala a Marta")).toBeVisible();
    expect(within(rows[1]!).getByText("WhatsApp")).toBeVisible();
    expect(screen.queryByRole("heading", { name: "Elige un canal" })).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
    await user.click(screen.getByRole("button", { name: "Añadir otro canal" }));
    expect(screen.getByRole("heading", { level: 2, name: "Elige un canal" })).toHaveFocus();
    const whatsapp = within(grid()).getByRole("button", { name: "Conectar WhatsApp" });
    expect(within(whatsapp).getByText("2 conectados")).toBeVisible();
    expect(within(whatsapp).getByText("Conectar otro número")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Añadir otro canal" })).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("dice «responde a todos salvo 2 excepciones» y «sin configurar»", () => {
    panel(channels(), {}, {
      pages: {
        [CH]: page({ config: { ...page().config, audience: { mode: "everyone", test_numbers: [], exceptions: ["+34600000001", "+34600000002"] }, escalation: { recipients: [], summary: true } } }),
        "44444444-4444-4444-8444-444444444442": page({ config: { ...page().config, audience: { mode: "unset", test_numbers: [], exceptions: [] }, escalation: { recipients: [], summary: true } } }),
      },
    });
    expect(screen.getByText("WhatsApp · responde a todos salvo 2 excepciones")).toBeVisible();
    expect(screen.getByText("WhatsApp · sin configurar: no responde a nadie")).toBeVisible();
  });
});

describe("el logo de WhatsApp en la configuración del canal", () => {
  it("va junto al número, en la cabecera del canal (H5)", () => {
    render(
      <LocaleProvider locale="es">
        <ChannelConfigPage refId={REF} agentId={RECEPCION} page={page()} history={HISTORY} canWrite={false} />
      </LocaleProvider>,
    );
    const header = screen.getByRole("heading", { level: 2, name: "+34 611 20 48 93" }).closest("header") as HTMLElement;
    expect(header.querySelector("[data-brand=whatsapp]")).not.toBeNull();
  });
});

describe("sin Meta en esta consola no hay botones apagados (QA 2026-10-30)", () => {
  it("solo el aviso de que lo conecta Auphere y el enlace para el dueño", async () => {
    panel(empty(), {}, { meta: null });
    await userEvent.click(within(grid()).getByRole("button", { name: "Conectar WhatsApp" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).queryAllByRole("radio")).toHaveLength(0);
    expect(within(dialog).queryByRole("button", { name: "Conectar" })).toBeNull();
    expect(within(dialog).getByRole("button", { name: "Compartir un enlace" })).toBeInTheDocument();
  });
});

describe("el alta de Meta que ya tiene la consola, con el modo elegido", () => {
  it("abre Meta con la configuración de ese modo y manda lo que devuelve a la API", async () => {
    sdk.loginWithMeta.mockResolvedValueOnce({ code: "c0de", waba_id: "w1", phone_number_id: "p1" });
    sdk.whatsappSignupAction.mockResolvedValueOnce(ok(SIGNED));
    const out = await runWhatsAppSignup({ refId: REF, meta: META, mode: "coexistence", t });
    expect(sdk.loginWithMeta).toHaveBeenCalledWith({ appId: "123", version: "v22.0", configId: "cfg-coex", mode: "coexistence" });
    expect(sdk.whatsappSignupAction).toHaveBeenCalledWith({ ref: REF, mode: "coexistence", code: "c0de", waba_id: "w1", phone_number_id: "p1" });
    expect(out).toEqual({ ok: true, data: SIGNED });
  });

  it("si se canceló mientras Meta estaba abierto, no llama a la API con lo que Meta devuelva tarde (049 7.2)", async () => {
    let late: (v: { code: string; waba_id: string }) => void = () => {};
    sdk.loginWithMeta.mockImplementationOnce(() => new Promise((resolve) => (late = resolve)));
    const controller = new AbortController();
    const onMetaDone = vi.fn();
    const out = runWhatsAppSignup({ refId: REF, meta: META, mode: "cloud_api", t, signal: controller.signal, onMetaDone });
    expect(sdk.loginWithMeta).toHaveBeenLastCalledWith(expect.objectContaining({ configId: "cfg-cloud", signal: controller.signal }));
    controller.abort();
    late({ code: "LATE", waba_id: "w-late" });
    await expect(out).resolves.toMatchObject({ ok: false, code: "cancelled" });
    expect(sdk.whatsappSignupAction).not.toHaveBeenCalledWith(expect.objectContaining({ code: "LATE" }));
    expect(onMetaDone).not.toHaveBeenCalled();
  });

  it("cuando Meta devuelve, avisa antes de llamar a la API, que ya no se cancela", async () => {
    const order: string[] = [];
    sdk.loginWithMeta.mockResolvedValueOnce({ code: "c0de", waba_id: "w1" });
    sdk.whatsappSignupAction.mockImplementationOnce(async () => {
      order.push("api");
      return ok(SIGNED);
    });
    const out = await runWhatsAppSignup({ refId: REF, meta: META, mode: "coexistence", t, signal: new AbortController().signal, onMetaDone: () => order.push("metaDone") });
    expect(order).toEqual(["metaDone", "api"]);
    expect(out).toEqual({ ok: true, data: SIGNED });
  });

  it("cerrar la ventana de Meta se dice «Se cerró la ventana de Meta», no como un error de Meta", async () => {
    const { SignupError } = await import("@/lib/meta-fb-sdk");
    sdk.loginWithMeta.mockRejectedValueOnce(new SignupError("cancelled"));
    const out = await runWhatsAppSignup({ refId: REF, meta: META, mode: "cloud_api", t });
    expect(out).toEqual({ ok: false, code: "cancelled", text: "Se cerró la ventana de Meta. No se conectó nada. Puedes volver a intentarlo cuando quieras." });
  });

  it("el cupo lleno no enseña el texto en inglés de la API", async () => {
    sdk.loginWithMeta.mockResolvedValueOnce({ code: "c0de", waba_id: "w1" });
    sdk.whatsappSignupAction.mockResolvedValueOnce({ ok: false, status: 409, message: "Channel quota reached: 3 of 3", code: null });
    const out = await runWhatsAppSignup({ refId: REF, meta: META, mode: "cloud_api", t });
    expect(out).toEqual({ ok: false, code: "quota", text: t("channels.proto.error.quota") });
  });
});

describe("spec 049: Instagram y Messenger para un partner con el canal en beta", () => {
  const OFFER = { app_id: "123", graph_version: "v26.0", channels: [{ kind: "instagram" as const, config_id: "cfg-ig" }] };

  it("Instagram se conecta desde su tarjeta y queda en este agente; Messenger sigue sin poder empezar", async () => {
    sdk.loginForCode.mockResolvedValueOnce("CODE");
    sdk.metaSocialConnectAction.mockResolvedValueOnce({
      ok: true,
      data: { status: "connected", channel: { id: CH3, username: "demo.store", display_name: "Demo" }, nonce: null, accounts: [] },
    });
    const { actions } = panel(empty({ meta_social: OFFER }));

    const instagram = within(grid()).getByRole("button", { name: /Instagram/ });
    expect(within(grid()).getAllByRole("button")).toHaveLength(2);
    const cards = within(grid()).getAllByRole("listitem");
    expect(cards[1]!.firstElementChild).toHaveAttribute("aria-disabled", "true");

    await userEvent.click(instagram);
    // AU-1: the same dialog as «Conectar WhatsApp»; «Conectar» opens Meta.
    const dialog = await screen.findByRole("dialog", { name: "Conectar Instagram" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Conectar" }));

    await waitFor(() => expect(sdk.metaSocialConnectAction).toHaveBeenCalledWith({ ref: REF, kind: "instagram", code: "CODE" }));
    expect(sdk.loginForCode).toHaveBeenCalledWith({ appId: "123", version: "v26.0", configId: "cfg-ig", prompt: "login" });
    await waitFor(() => expect(actions.connect!.move).toHaveBeenCalledWith({ ref: REF, channel: CH3, to: RECEPCION }));
    expect(toast.success).toHaveBeenCalledWith("@demo.store conectado. Configura a quién responde para que el agente empiece.");
    // Like a WhatsApp number: straight to its page to set it up.
    await waitFor(() => expect(router.push).toHaveBeenCalledWith(expect.stringContaining(CH3)));
  });

  it("requisito 7.2: cancelar la espera de Meta vuelve a «Elegir canal», y lo que Meta mande tarde no conecta", async () => {
    let late: (code: string) => void = () => {};
    sdk.loginForCode.mockImplementationOnce(() => new Promise<string>((r) => (late = r)));
    panel(empty({ meta_social: OFFER }));

    await userEvent.click(within(grid()).getByRole("button", { name: /Instagram/ }));
    await userEvent.click(within(await screen.findByRole("dialog", { name: "Conectar Instagram" })).getByRole("button", { name: "Conectar" }));
    expect(await screen.findByText("Estamos en la ventana de Meta")).toBeInTheDocument();
    expect(steps()[1]).toHaveAttribute("aria-current", "step");

    await userEvent.click(screen.getByRole("button", { name: "Cancelar" }));
    expect(screen.queryByText("Estamos en la ventana de Meta")).toBeNull();
    expect(steps()[0]).toHaveAttribute("aria-current", "step");
    expect(within(grid()).getByRole("button", { name: /Instagram/ })).toBeEnabled();

    late("LATE");
    await new Promise((r) => setTimeout(r, 0));
    // Este fichero no limpia los mocks entre pruebas: lo que importa es el código tardío.
    expect(sdk.metaSocialConnectAction).not.toHaveBeenCalledWith(expect.objectContaining({ code: "LATE" }));
  });

  // AU-1 (2026-12-04): el enlace del dueño estaba en una línea bajo la
  // rejilla, fuera de la vista. Ahora se llega como en WhatsApp: desde el
  // diálogo de la tarjeta, «Compartir un enlace».
  it("AU-1: «Compartir un enlace» desde «Conectar Instagram» crea el enlace de Instagram; ya no hay línea bajo la rejilla", async () => {
    const user = userEvent.setup();
    const url = "https://consola.auphere.com/connect/instagram/tok_abcdefghijklmnop";
    const create = vi.fn(async () => ok({ id: LINK, url, mode: "meta_login" as const, expires_at: "2026-11-03T10:00:00Z", channel: "instagram" as const }));
    const { container } = panel(empty({ meta_social: OFFER }), { ownerLink: { create, revoke: vi.fn(async () => ok(null)) } });
    expect(container.querySelector("[data-slot=social-owner-links]")).toBeNull();
    expect(screen.queryByRole("button", { name: /Enviar enlace de Instagram/ })).toBeNull();

    await user.click(within(grid()).getByRole("button", { name: /Instagram/ }));
    await user.click(within(await screen.findByRole("dialog", { name: "Conectar Instagram" })).getByRole("button", { name: "Compartir un enlace" }));
    const dialog = await screen.findByRole("dialog", { name: "Enlace para el cliente" });
    await user.click(within(dialog).getByRole("button", { name: "Crear enlace" }));
    expect(create).toHaveBeenCalledWith(expect.objectContaining({ ref: REF, agent: RECEPCION, channel: "instagram" }));
    await user.click(screen.getByRole("button", { name: "Listo, ya lo compartí" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.getByRole("region", { name: "Enlace enviado al cliente · Instagram" })).toBeVisible();
  });

  it("AU-1: con un enlace de Instagram pendiente, su tarjeta avisa como la de WhatsApp y no abre nada", async () => {
    const user = userEvent.setup();
    panel(empty({ meta_social: OFFER, pending_links: [{ id: LINK, mode: "meta_login", expires_at: "2026-11-03T10:00:00Z", channel: "instagram" }] }));
    await user.click(within(grid()).getByRole("button", { name: /Instagram/ }));
    expect(toast.warning).toHaveBeenCalledWith("Ya hay un enlace pendiente para este canal. Revócalo para empezar otra conexión.");
    expect(screen.queryByRole("dialog", { name: "Conectar Instagram" })).toBeNull();
  });

  it("AU-1: Instagram con su Página pregunta cómo se entra en el mismo diálogo y abre Meta con esa configuración", async () => {
    const user = userEvent.setup();
    sdk.loginForCode.mockImplementationOnce(() => new Promise<string>(() => {}));
    const withPage = { ...OFFER, channels: [{ kind: "instagram" as const, config_id: "cfg-ig", page_config_id: "cfg-page" }] };
    panel(empty({ meta_social: withPage }));
    await user.click(within(grid()).getByRole("button", { name: /Instagram/ }));
    const dialog = await screen.findByRole("dialog", { name: "Conectar Instagram" });
    expect(within(dialog).getByRole("radio", { name: /Con Facebook y tu Página/ })).toBeChecked();
    await user.click(within(dialog).getByRole("radio", { name: /Con Instagram/ }));
    await user.click(within(dialog).getByRole("button", { name: "Conectar" }));
    await waitFor(() => expect(sdk.loginForCode).toHaveBeenLastCalledWith({ appId: "123", version: "v26.0", configId: "cfg-ig", prompt: "login" }));
    expect(screen.queryByRole("dialog", { name: "¿Cómo entras a Meta?" })).toBeNull();
  });
});

