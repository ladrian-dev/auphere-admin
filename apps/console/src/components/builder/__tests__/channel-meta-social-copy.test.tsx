import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { LocaleProvider } from "@/i18n/client";
import type { ChannelPage } from "@/lib/backend/channel-config-types";

import { RECEPCION, REF, ok, page } from "./channel-fixtures";

const toast = vi.hoisted(() => Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), warning: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
vi.mock("next/navigation", () => ({ usePathname: () => "/", useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }) }));
vi.mock("@/app/(console)/clients/[ref]/agents/channel-actions", () => ({}));
const list = vi.hoisted(() => vi.fn(async () => ({ ok: true, data: { items: [] as unknown[], approved: 0, rejected: 0, pending: 0 } })));
vi.mock("@/app/(console)/clients/[ref]/channels/actions", () => ({ listTemplatesAction: list }));

const { ChannelConfigPage } = await import("../channel-page");
const { ChannelWizard } = await import("../channel-picker");
type Actions = NonNullable<React.ComponentProps<typeof ChannelConfigPage>["actions"]>;

/**
 * Spec 049, apertura a todos los partners (2026-11-20). La página de un canal
 * se hizo para WhatsApp y en Instagram y Messenger seguía hablando de «este
 * número», de un modo de prueba que allí no existe y de conservar las
 * conversaciones al desconectar, cuando lo que pasa (requisito 5.3, y lo que
 * se le dijo a Meta) es que se borran a los 30 días. La pantalla no miente
 * (constitución §V): cada canal dice lo que de verdad hace.
 */

const social = (type: "instagram" | "messenger", over: Partial<ChannelPage> = {}) =>
  page({
    type,
    identifier: type === "instagram" ? "@demo.store" : "Demo Store",
    visible_state: { code: "everyone", tone: "positive", reason: null },
    config: {
      audience: { mode: "everyone", test_numbers: [], exceptions: [] },
      escalation: { recipients: [], summary: true },
      wait_message: null,
      notify_from: "none",
    },
    // La API da la sección «Comentarios» a los dos (`_COMMENT_CHANNELS`).
    instagram_comments: { enabled: true, public_reply: null },
    ...over,
  });

function view(p: ChannelPage) {
  const actions: Actions = {
    save: vi.fn(),
    undo: vi.fn(),
    reload: vi.fn(async () => ok(p)),
    history: vi.fn(async () => ok([])),
    comments: vi.fn(),
    menu: { move: vi.fn(), pause: vi.fn(), resume: vi.fn(), disconnect: vi.fn() },
  };
  return render(
    <LocaleProvider locale="es">
      <ChannelConfigPage refId={REF} agentId={RECEPCION} page={p} history={[]} canWrite actions={actions} />
    </LocaleProvider>,
  );
}

describe.each(["instagram", "messenger"] as const)("la página de un canal de %s", (type) => {
  it("«A quién responde» no promete un modo de prueba que no hay ni excepciones", () => {
    view(social(type));
    const section = screen.getByRole("region", { name: "A quién responde" });
    expect(within(section).getByText(/Aquí no hay modo de prueba/)).toBeVisible();
    expect(within(section).getByText("Responde a todas las personas que le escriban.")).toBeVisible();
    expect(section.textContent).not.toMatch(/número|excepciones|tu equipo antes/);
  });

  it("los avisos llegan por correo y por la Bandeja, y no ofrece WhatsApp (spec 095, 5)", async () => {
    const user = userEvent.setup();
    const p = social(type);
    view({ ...p, config: { ...p.config, escalation: { recipients: [{ name: "Marta", via: "whatsapp", phone_e164: "+34600000009" }], summary: true } } });
    const from = document.querySelector("[data-slot=notify-from]") as HTMLElement;
    expect(from.textContent).toBe("En Instagram y Messenger los avisos llegan por correo y por la Bandeja.");
    // El de antes por WhatsApp se ve, con su nota, y no se puede volver a elegir.
    expect(screen.getByText("Este canal no tiene número de WhatsApp desde el que avisar. Cambia la vía a correo o Bandeja.")).toBeVisible();
    expect(screen.getByRole("option", { name: "WhatsApp (no disponible)" })).toBeDisabled();
    // Una persona nueva empieza por correo, sin WhatsApp entre las vías.
    await user.click(screen.getByRole("button", { name: "Añadir persona" }));
    const second = screen.getByRole("group", { name: "Persona 2" });
    expect(within(second).getByRole("combobox", { name: "Por dónde" })).toHaveValue("email");
    expect(within(second).queryByRole("option", { name: /WhatsApp/ })).toBeNull();
    expect(document.querySelector("[data-slot=escalation-notice]")).toBeNull();
  });

  it("al desconectar dice que los mensajes se borran a los 30 días, salvo que se vuelva a conectar", async () => {
    const user = userEvent.setup();
    const p = social(type);
    view(p);
    await user.click(screen.getByRole("button", { name: `Más acciones de ${p.identifier}` }));
    await user.click(within(await screen.findByRole("menu")).getByRole("menuitem", { name: "Desconectar" }));
    const dialog = await screen.findByRole("dialog", { name: `¿Desconectar ${p.identifier}?` });
    expect(within(dialog).getByText(/se borran a los 30 días, salvo que lo vuelvas a conectar antes/)).toBeVisible();
    expect(dialog.textContent).not.toMatch(/se conservan/);
  });

  it("al pasarlo a otro agente lo llama canal, no número (7.4)", async () => {
    const user = userEvent.setup();
    const p = social(type);
    view(p);
    await user.click(screen.getByRole("button", { name: `Más acciones de ${p.identifier}` }));
    await user.click(within(await screen.findByRole("menu")).getByRole("menuitem", { name: "Pasar a otro agente" }));
    const dialog = await screen.findByRole("dialog", { name: `Pasar ${p.identifier} a otro agente` });
    expect(within(dialog).getByRole("button", { name: "Pasar el canal" })).toBeVisible();
    expect(dialog.textContent).not.toMatch(/número/);
  });

  it("desconectado, recuerda el plazo de 30 días", () => {
    view(social(type, { status: "disconnected", visible_state: { code: "disconnected", tone: "muted", reason: null }, allowed: [] }));
    expect(screen.getByText(/se borran a los 30 días de desconectarlo/)).toBeVisible();
    expect(screen.queryByText(/Este número está desconectado/)).toBeNull();
  });
});

describe("textos que valen para cualquier canal", () => {
  it("quién decide pasar a una persona es el agente, no el canal", () => {
    view(social("instagram"));
    expect(screen.getByText("Lo decide el agente, no el canal.")).toBeVisible();
  });

  it("WhatsApp sigue con su modo de prueba, sus excepciones y su plantilla de avisos", async () => {
    const p = page();
    view({ ...p, config: { ...p.config, notify_from: "none" } });
    const section = screen.getByRole("region", { name: "A quién responde" });
    expect(within(section).getByText("Prueba con tu equipo antes de abrirlo a todos. Vale solo para este número.")).toBeVisible();
    // Spec 095 (2.1): la alerta nombra la plantilla y ofrece crearla. Nunca habla del número de Auphere (1.4).
    expect(await screen.findByText("Falta la plantilla de aviso")).toBeVisible();
    const box = document.querySelector("[data-slot=escalation-notice]") as HTMLElement;
    expect(box.textContent).toContain("alert_escalation_v1");
    expect(within(box).getByRole("button", { name: "Crear la plantilla de aviso" })).toBeVisible();
    expect(screen.getByRole("region", { name: "Escalado a personas" }).textContent).not.toMatch(/Auphere/);
  });
});

describe("la plantilla de aviso rechazada (spec 095, 2.2)", () => {
  it("dice el motivo de Meta y se corrige desde la alerta, con el editor de siempre", async () => {
    const user = userEvent.setup();
    const rejected = {
      id: "t1",
      name: "alert_escalation_v1",
      language: "es",
      category: "UTILITY",
      status: "REJECTED",
      quality_score: null,
      components: [{ type: "BODY", text: "Cliente: {{1}}. Motivo: {{2}}." }],
      rejection_reason: "INVALID_FORMAT",
      suggested_action: "none",
      last_event_at: null,
      edit_blocker: null,
      version: "v1",
      draft: { category: "UTILITY", header_text: null, body_text: "Cliente: {{1}}. Motivo: {{2}}.", footer_text: null, buttons: [], examples: { "1": "Lucía", "2": "Cambiar la cita" } },
      system_variables: { mode: "exact", variables: ["1", "2"] },
    };
    list.mockResolvedValueOnce({ ok: true, data: { items: [rejected], approved: 0, rejected: 1, pending: 0 } });
    const p = page();
    view({ ...p, config: { ...p.config, notify_from: "none" } });
    expect(await screen.findByText("Meta rechazó la plantilla de aviso")).toBeVisible();
    expect(screen.getByText("Lo que dice Meta: INVALID_FORMAT")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Corregirla" }));
    const dialog = await screen.findByRole("dialog", { name: "Editar plantilla" });
    expect(within(dialog).getAllByText("alert_escalation_v1").length).toBeGreaterThan(0);
  });
});

describe("conectar otra cuenta o Página", () => {
  it("Messenger conecta Páginas, no cuentas", () => {
    render(
      <LocaleProvider locale="es">
        <ChannelWizard step={0} connected={{ whatsapp: 0, instagram: 1, messenger: 1 }} available={["instagram", "messenger"]} onConnect={vi.fn()} />
      </LocaleProvider>,
    );
    expect(within(screen.getByRole("button", { name: /Messenger/ })).getByText("Conectar otra Página")).toBeVisible();
    expect(within(screen.getByRole("button", { name: /Instagram/ })).getByText("Conectar otra cuenta")).toBeVisible();
  });
});
