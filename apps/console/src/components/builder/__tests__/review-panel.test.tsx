import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";

import { AGENT, REF, REVIEW, fail, ok } from "./quality-fixtures";

const toast = vi.hoisted(() => Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }));
vi.mock("sonner", () => ({ toast }));
vi.mock("@/app/(console)/clients/[ref]/agents/quality-actions", () => ({ reviewAction: vi.fn() }));
vi.mock("@/app/(console)/clients/[ref]/agents/builder-actions", () => ({ decideProposalAction: vi.fn() }));

const { ReviewPanel } = await import("../review-panel");
type Actions = NonNullable<React.ComponentProps<typeof ReviewPanel>["actions"]>;

/**
 * Spec 047 (historia 8, T089; requisito 22) — la revisión: cada comprobación
 * con su resultado de verdad (sin «✓» fijos), cada hallazgo con «Bloquea» o
 * «Avisa» y su arreglo: un enlace, abrir el bloque o aplicar la propuesta.
 */

function screenWith(props: Partial<React.ComponentProps<typeof ReviewPanel>> = {}, actions: Partial<Actions> = {}) {
  const full: Actions = {
    load: vi.fn(async () => ok(REVIEW)),
    decide: vi.fn(async () => ok({ id: "p", status: "applied", draft_revision: 5 })),
    ...actions,
  };
  const onEdit = vi.fn();
  const onApplied = vi.fn();
  const view = render(
    <LocaleProvider locale="es">
      <ReviewPanel refId={REF} agentId={AGENT} canWrite onEdit={onEdit} onApplied={onApplied} actions={full} {...props} />
    </LocaleProvider>,
  );
  return { ...view, actions: full, onEdit, onApplied };
}

const finding = (text: string) => screen.getByText(text).closest("[data-slot=review-finding]") as HTMLElement;

beforeEach(() => toast.success.mockClear());

describe("la revisión (22.2, 22.3)", () => {
  it("cada comprobación dice su resultado real y cada hallazgo su gravedad, y pasa axe", async () => {
    const { container } = screenWith();
    const checks = await screen.findByRole("list", { name: "Comprobaciones" });
    const items = within(checks).getAllByRole("listitem");
    expect(items).toHaveLength(8);
    expect(within(checks).getByText(/Horario del negocio/)).toBeVisible();
    expect(items.filter((li) => li.dataset.ok === "true")).toHaveLength(4);
    expect(within(items[0]!).getByText("1 hallazgo")).toBeVisible();
    expect(within(items[2]!).getByText("Sin problemas")).toBeVisible();
    expect(within(finding("Contradice la ficha: horario del domingo.")).getByText("Avisa")).toBeVisible();
    expect(within(finding("Cita una herramienta que no existe: reservas.borrar.")).getByText("Bloquea")).toBeVisible();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("cada arreglo lleva a su sitio, abre el bloque o aplica la propuesta", async () => {
    const user = userEvent.setup();
    const { actions, onEdit, onApplied } = screenWith();
    await screen.findByRole("list", { name: "Hallazgos" });
    expect(within(finding("La habilidad Reservas necesita Google Calendar y no está conectada.")).getByRole("link", { name: "Ir a Conectores" })).toHaveAttribute(
      "href",
      `/clients/${REF}/agents/${AGENT}?tab=integrations`,
    );
    expect(within(finding("El servicio Tinte no tiene precio.")).getByRole("link", { name: "Ir a Servicios" })).toHaveAttribute(
      "href",
      `/clients/${REF}/business#business-services`,
    );
    await user.click(within(finding("Contradice la ficha: horario del domingo.")).getByRole("button", { name: "Arreglar en el borrador" }));
    expect(onEdit).toHaveBeenCalledWith("/instructions/sections/0/body");
    await user.click(screen.getByRole("button", { name: "Aplicar el arreglo" }));
    expect(actions.decide).toHaveBeenCalledWith({ ref: REF, agent: AGENT, proposal: "88888888-8888-4888-8888-888888888888", decision: "apply" });
    await waitFor(() => expect(onApplied).toHaveBeenCalled());
  });

  it("quien solo lee ve los hallazgos y sus enlaces, sin aplicar ni editar", async () => {
    screenWith({ canWrite: false });
    await screen.findByRole("list", { name: "Hallazgos" });
    expect(screen.getByRole("link", { name: "Ir a Conectores" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Aplicar el arreglo" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Arreglar en el borrador" })).toBeNull();
  });

  it("se vuelve a leer cuando cambia el borrador, y dice si falló", async () => {
    const load = vi.fn<Actions["load"]>().mockResolvedValueOnce(ok(REVIEW)).mockResolvedValueOnce(fail(500));
    const { rerender } = screenWith({}, { load });
    await screen.findByRole("list", { name: "Hallazgos" });
    rerender(
      <LocaleProvider locale="es">
        <ReviewPanel refId={REF} agentId={AGENT} canWrite refreshKey={1} actions={{ load, decide: vi.fn() }} />
      </LocaleProvider>,
    );
    expect(await screen.findByText("No se pudo revisar.")).toBeVisible();
    expect(load).toHaveBeenCalledTimes(2);
  });
});

/**
 * Spec 047, enmienda del 2026-10-30 (T228; requisito 65.5;
 * `contracts/console-api.md` §11 «La puerta»): en un agente estructurado,
 * `promises_without_tool` llega con `severity: "block"` y `fix {kind: "edit",
 * pointer}`. Se enseña como bloqueo y el arreglo lleva al texto que promete,
 * sin «Conectar»: no hay conector que lo haga.
 */
describe("la revisión · promesas sin herramienta (65.5)", () => {
  const PROMISE = {
    ...REVIEW,
    findings: [
      {
        code: "promises_without_tool",
        severity: "block" as const,
        message: "El procedimiento «Cobrar» promete cobrar y ninguna herramienta lo hace.",
        pointer: "/procedures/1/steps",
        fix: { kind: "edit" as const, pointer: "/procedures/1/steps" },
      },
    ],
  };

  it("bloquea y «Arreglar en el borrador» lleva al punto, sin «Conectar»", async () => {
    const user = userEvent.setup();
    const { onEdit, container } = screenWith({}, { load: vi.fn(async () => ok(PROMISE)) });
    await screen.findByRole("list", { name: "Hallazgos" });
    const row = finding("El procedimiento «Cobrar» promete cobrar y ninguna herramienta lo hace.");
    expect(within(row).getByText("Bloquea")).toBeVisible();
    expect(within(row).queryByRole("link")).toBeNull();
    expect(within(row).queryByRole("button", { name: /Conectar/ })).toBeNull();
    await user.click(within(row).getByRole("button", { name: "Arreglar en el borrador" }));
    expect(onEdit).toHaveBeenCalledWith("/procedures/1/steps");
    expect(await axeViolations(container)).toEqual([]);
  });
});

/**
 * Spec 057 (T022; requisitos 3.8 y 4.1; `contracts/console-api.md` §9) — dos
 * hallazgos nuevos, los dos «Avisa»: `forbids_agenda` (el agente lleva la agenda
 * y un texto la prohíbe: una fila por texto, con el bloque donde está y «Pedir la
 * propuesta», que lleva a la fila de la agenda) y `agenda_not_ready` (qué le
 * falta a Reservas y dónde se completa). `no_hours` llega como «Avisa» con un
 * agente que reserva, y se pinta igual.
 */
describe("la revisión · la agenda (spec 057)", () => {
  const AGENDA_REVIEW = {
    ...REVIEW,
    findings: [
      {
        code: "forbids_agenda",
        severity: "warn" as const,
        message: "Tiene la agenda y este texto dice que el equipo confirma la cita.",
        pointer: "/procedures/0/steps",
        fix: { kind: "edit" as const, pointer: "/procedures/0/steps" },
      },
      {
        code: "forbids_agenda",
        severity: "warn" as const,
        message: "Tiene la agenda y este disparador dice que la agenda no está activa.",
        pointer: "/escalation/triggers/2",
      },
      {
        code: "agenda_not_ready",
        severity: "warn" as const,
        message: "A Reservas le falta algo para tomar citas.",
        reasons: ["no_staff", "hours_missing"],
        fix: { kind: "link" as const, target: "reservas" },
      },
      { code: "no_hours", severity: "warn" as const, message: "El negocio no tiene horario.", fix: { kind: "link" as const, target: "business/hours" } },
    ],
  };

  it("`forbids_agenda`: una fila por texto, con su bloque y «Pedir la propuesta»; pasa axe", async () => {
    const user = userEvent.setup();
    const onAgenda = vi.fn();
    const { container, onEdit } = screenWith({ onAgenda }, { load: vi.fn(async () => ok(AGENDA_REVIEW)) });
    await screen.findByRole("list", { name: "Hallazgos" });
    const step = finding("Tiene la agenda y este texto dice que el equipo confirma la cita.");
    expect(within(step).getByText("Avisa")).toBeVisible();
    expect(within(step).getByText("En Procedimientos")).toBeVisible();
    await user.click(within(step).getByRole("button", { name: "Arreglar en el borrador" }));
    expect(onEdit).toHaveBeenCalledWith("/procedures/0/steps");
    const trigger = finding("Tiene la agenda y este disparador dice que la agenda no está activa.");
    expect(within(trigger).getByText("En Cuándo pasa a una persona")).toBeVisible();
    await user.click(within(trigger).getByRole("button", { name: "Pedir la propuesta" }));
    expect(onAgenda).toHaveBeenCalledTimes(1);
    expect(await axeViolations(container)).toEqual([]);
  });

  it("`agenda_not_ready`: qué falta, dónde se completa, y avisa sin bloquear", async () => {
    screenWith({}, { load: vi.fn(async () => ok(AGENDA_REVIEW)) });
    await screen.findByRole("list", { name: "Hallazgos" });
    const row = finding("A Reservas le falta algo para tomar citas.");
    expect(within(row).getByText("Avisa")).toBeVisible();
    expect(within(row).getByText("Nadie del equipo está dado de alta en Reservas.")).toBeVisible();
    // Spec 097 (12.1): the partner sets the team up in Negocio › Equipo.
    expect(within(row).getByRole("link", { name: "Ir a Equipo" })).toHaveAttribute("href", `/clients/${REF}/business#business-team`);
    expect(within(row).queryByText("Lo completa el cliente en Reservas, en Ajustes.")).toBeNull();
    expect(within(row).getByRole("link", { name: "Ir a Horario" })).toHaveAttribute("href", `/clients/${REF}/business#business-hours`);
    expect(within(finding("El negocio no tiene horario.")).getByText("Avisa")).toBeVisible();
  });

  it("quien solo lee no pide la propuesta", async () => {
    screenWith({ canWrite: false, onAgenda: vi.fn() }, { load: vi.fn(async () => ok(AGENDA_REVIEW)) });
    await screen.findByRole("list", { name: "Hallazgos" });
    expect(screen.queryByRole("button", { name: "Pedir la propuesta" })).toBeNull();
  });
});
