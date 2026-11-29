import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { axeViolations } from "@nexus/ui/test/axe";

import { LocaleProvider } from "@/i18n/client";
import type { QualityJob } from "@/lib/backend/agent-quality-types";
import type { Faqs } from "@/lib/backend/business-sections";
import type { BusinessRecord, Suggestion } from "@/lib/backend/client-records";

vi.mock("sonner", () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }) }));
vi.mock("@/app/(console)/clients/[ref]/business/actions", () => ({
  createFaqAction: vi.fn(),
  updateFaqAction: vi.fn(),
  archiveFaqAction: vi.fn(),
  reloadSectionAction: vi.fn(),
}));
vi.mock("@/app/(console)/clients/[ref]/client-v2-actions", () => ({ decideSuggestionAction: vi.fn(), getBusinessAction: vi.fn() }));
vi.mock("@/app/(console)/clients/[ref]/business/client-builder-actions", () => ({ suggestFaqAction: vi.fn(), clientBuilderJobAction: vi.fn() }));

const { FaqsSection } = await import("../faqs-section");
type Result<T> = { ok: true; data: T } | { ok: false; status: number; message: string; code?: string | null };
type Actions = NonNullable<React.ComponentProps<typeof FaqsSection>["actions"]>;

/**
 * Spec 084, historia 2 (requisitos 3.1–3.12) — en Negocio › Preguntas frecuentes, quien
 * escribe ve una o dos sugerencias por confirmar, con el total en el título, y «Sugerir
 * otra»: saca primero la siguiente que espera, sin llamar a nada; sin ninguna esperando,
 * pide una al constructor, con un esqueleto mientras piensa. Quien solo lee las ve todas,
 * sin botones.
 */

const REF = "barberia-cultor";
const JOB = "66666666-6666-4666-8666-666666666666";
const FAQS: Faqs = {
  allowed: ["edit"],
  revision: 5,
  state: "complete",
  created_id: null,
  items: [{ id: "f0000000-0000-4000-8000-000000000001", q: "¿Hay aparcamiento?", a: "Sí, en la calle de atrás.", suggested: false }],
};

function proposal(n: number, q = `¿Pregunta ${n}?`): Suggestion {
  return {
    id: `50000000-0000-4000-8000-00000000000${n}`,
    pointer: "/faqs/-",
    section: "faqs",
    proposed_value: { q, a: `Respuesta ${n}.` },
    current_value: null,
    source: "builder",
    source_url: null,
    translated_from: null,
    created_at: `2026-11-26T10:0${n}:00Z`,
  };
}

const ok = <T,>(data: T) => ({ ok: true as const, data });
const job = (over: Partial<QualityJob>): QualityJob => ({
  job_id: JOB,
  kind: "client_builder",
  status: "done",
  agent_id: null,
  progress: null,
  result: { sections: { policies: [], faqs: [] }, agents: [], discarded: [] },
  error_code: null,
  created_at: "2026-11-29T10:00:00Z",
  finished_at: "2026-11-29T10:00:05Z",
  ...over,
});
const record = (suggestions: Suggestion[]) => ({ suggestions }) as unknown as BusinessRecord;

function actions(over: Partial<Actions> = {}): Actions {
  return {
    create: vi.fn(),
    update: vi.fn(),
    archive: vi.fn(),
    decide: vi.fn(async () => ok({ decision: "discarded" })),
    reload: vi.fn(async () => ok(FAQS)),
    suggest: vi.fn(async () => ok({ job_id: JOB })),
    poll: vi.fn(async () => ok(job({}))),
    load: vi.fn(async () => ok(record([]))),
    ...over,
  };
}

function section({ suggestions, canWrite = true, faqs = FAQS, acts = actions() }: { suggestions: Suggestion[] | null; canWrite?: boolean; faqs?: Faqs; acts?: Actions }) {
  const view = render(
    <LocaleProvider locale="es">
      <FaqsSection refId={REF} faqs={faqs} suggestions={suggestions} canWrite={canWrite} actions={acts} wait={async () => undefined} />
    </LocaleProvider>,
  );
  return { ...view, acts };
}

const cards = () => screen.queryAllByRole("listitem").filter((li) => li.getAttribute("data-slot") === "business-suggestion");
const cardTitles = () => cards().map((li) => within(li).getAllByText(/^¿/)[0]!.textContent);

describe("FaqsSection — sugerencias pocas y «Sugerir otra» (spec 084)", () => {
  it("3.1 y 3.10: quien escribe ve dos y el total en el título; quien solo lee, todas y sin botones", async () => {
    const six = [1, 2, 3, 4, 5, 6].map((n) => proposal(n));
    const { container, unmount } = section({ suggestions: six });
    expect(screen.getByRole("heading", { name: "Por confirmar · 6" })).toBeVisible();
    expect(cardTitles()).toEqual(["¿Pregunta 1?", "¿Pregunta 2?"]);
    expect(screen.getByRole("button", { name: "Sugerir otra" })).toBeVisible();
    expect(await axeViolations(container)).toEqual([]);
    unmount();

    section({ suggestions: six, canWrite: false });
    expect(cards()).toHaveLength(6);
    expect(screen.queryByRole("button", { name: "Sugerir otra" })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Aceptar/ })).toBeNull();
  });

  it("3.1: las más antiguas primero, aunque lleguen en otro orden", () => {
    section({ suggestions: [proposal(3), proposal(1), proposal(2)] });
    expect(cardTitles()).toEqual(["¿Pregunta 1?", "¿Pregunta 2?"]);
  });

  it("3.2: decidir una enseña en su sitio la siguiente que espera", async () => {
    const user = userEvent.setup();
    const { acts } = section({ suggestions: [proposal(1), proposal(2), proposal(3)] });
    await user.click(screen.getByRole("button", { name: "Descartar ¿Pregunta 1?" }));
    expect(acts.decide).toHaveBeenCalledWith({ ref: REF, id: proposal(1).id, decision: "discard" });
    await waitFor(() => expect(cardTitles()).toEqual(["¿Pregunta 2?", "¿Pregunta 3?"]));
    expect(screen.getByRole("heading", { name: "Por confirmar · 2" })).toBeVisible();
  });

  it("3.3: con alguna esperando, «Sugerir otra» la enseña sin llamar al constructor, y lo anuncia", async () => {
    const user = userEvent.setup();
    const { acts } = section({ suggestions: [proposal(1), proposal(2), proposal(3)] });
    const more = screen.getByRole("button", { name: "Sugerir otra" });
    await user.click(more);
    expect(cardTitles()).toEqual(["¿Pregunta 1?", "¿Pregunta 2?", "¿Pregunta 3?"]);
    expect(acts.suggest).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Nueva sugerencia: ¿Pregunta 3?");
    expect(more).toHaveFocus();
  });

  it("3.4 y 3.6: sin ninguna esperando, pide una; esqueleto y estado anunciado mientras piensa; luego la nueva, con el foco en el botón", async () => {
    const user = userEvent.setup();
    let finish: (value: Result<QualityJob>) => void = () => undefined;
    const fresh = proposal(2, "¿Tenéis wifi?");
    const acts = actions({
      poll: vi.fn(() => new Promise<Result<QualityJob>>((resolve) => (finish = resolve))),
      load: vi.fn(async () => ok(record([proposal(1), fresh]))),
    });
    const { container } = section({ suggestions: [proposal(1)], acts });
    const more = screen.getByRole("button", { name: "Sugerir otra" });
    await user.click(more);
    expect(acts.suggest).toHaveBeenCalledWith({ ref: REF });
    const list = screen.getByRole("list", { name: "Por confirmar · 1" });
    await waitFor(() => expect(list).toHaveAttribute("aria-busy", "true"));
    expect(container.querySelector("[data-slot='faq-suggestion-skeleton']")).not.toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("Pensando otra pregunta…");
    expect(more).toHaveAttribute("aria-busy", "true");
    expect(more).toHaveFocus();
    expect(await axeViolations(container)).toEqual([]);

    finish(ok(job({ result: { sections: { policies: [], faqs: [fresh.id] }, agents: [], discarded: [] } })));
    await waitFor(() => expect(cardTitles()).toEqual(["¿Pregunta 1?", "¿Tenéis wifi?"]));
    expect(acts.poll).toHaveBeenCalledWith({ ref: REF, job: JOB });
    expect(container.querySelector("[data-slot='faq-suggestion-skeleton']")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("Nueva sugerencia: ¿Tenéis wifi?");
    expect(more).toHaveFocus();
    expect(more).not.toHaveAttribute("aria-busy");
  });

  it("3.4: la nueva se ve aunque ya hubiera dos a la vista", async () => {
    const user = userEvent.setup();
    const fresh = proposal(3, "¿Tenéis wifi?");
    const acts = actions({
      poll: vi.fn(async () => ok(job({ result: { sections: { policies: [], faqs: [fresh.id] }, agents: [], discarded: [] } }))),
      load: vi.fn(async () => ok(record([proposal(1), proposal(2), fresh]))),
    });
    section({ suggestions: [proposal(1), proposal(2)], acts });
    await user.click(screen.getByRole("button", { name: "Sugerir otra" }));
    await waitFor(() => expect(cardTitles()).toContain("¿Tenéis wifi?"));
  });

  it("3.7: si no sale ninguna distinta, lo dice y deja volver a pedirla", async () => {
    const user = userEvent.setup();
    const { acts } = section({ suggestions: [proposal(1)] });
    await user.click(screen.getByRole("button", { name: "Sugerir otra" }));
    expect(await screen.findByText(/No se nos ocurre otra distinta de las que ya tienes/)).toBeVisible();
    expect(acts.load).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Sugerir otra" }));
    await waitFor(() => expect(acts.suggest).toHaveBeenCalledTimes(2));
  });

  it("3.8: si el trabajo falla, lo dice con «Reintentar», que lo vuelve a pedir", async () => {
    const user = userEvent.setup();
    const acts = actions({ poll: vi.fn(async () => ok(job({ status: "failed", result: null, error_code: "builder_unavailable" }))) });
    section({ suggestions: [proposal(1)], acts });
    await user.click(screen.getByRole("button", { name: "Sugerir otra" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("No pudimos pensar otra pregunta.");
    await user.click(within(alert).getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(acts.suggest).toHaveBeenCalledTimes(2));
  });

  it("3.8: si consultar el trabajo revienta, no se queda pensando: lo dice y deja reintentar", async () => {
    const user = userEvent.setup();
    const acts = actions({ poll: vi.fn(async () => Promise.reject(new Error("network"))) });
    const { container } = section({ suggestions: [proposal(1)], acts });
    await user.click(screen.getByRole("button", { name: "Sugerir otra" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos pensar otra pregunta.");
    expect(container.querySelector("[data-slot='faq-suggestion-skeleton']")).toBeNull();
    expect(screen.getByRole("button", { name: "Sugerir otra" })).not.toHaveAttribute("aria-disabled");
  });

  it("3.8: si la consulta falla una y otra vez, deja de esperar y lo dice", async () => {
    const user = userEvent.setup();
    const poll = vi.fn<Actions["poll"]>(async () => ({ ok: false as const, status: 503, message: "unavailable" }));
    section({ suggestions: [proposal(1)], acts: actions({ poll }) });
    await user.click(screen.getByRole("button", { name: "Sugerir otra" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos pensar otra pregunta.");
    expect(poll.mock.calls.length).toBeGreaterThan(5);
  });

  it("3.8: «Reintentar» deja el foco en «Sugerir otra», que vuelve a pensar", async () => {
    const user = userEvent.setup();
    const poll = vi.fn<Actions["poll"]>().mockResolvedValueOnce(ok(job({ status: "failed", result: null, error_code: "builder_unavailable" }))).mockImplementation(() => new Promise(() => undefined));
    section({ suggestions: [proposal(1)], acts: actions({ poll }) });
    await user.click(screen.getByRole("button", { name: "Sugerir otra" }));
    await user.click(within(await screen.findByRole("alert")).getByRole("button", { name: "Reintentar" }));
    const more = screen.getByRole("button", { name: "Sugerir otra" });
    expect(more).toHaveFocus();
    await waitFor(() => expect(more).toHaveAttribute("aria-busy", "true"));
  });

  it("3.6: si falló al leer la nueva, reintentar vuelve a enseñar que piensa (y no paga otra)", async () => {
    const user = userEvent.setup();
    const fresh = proposal(2, "¿Tenéis wifi?");
    const load = vi.fn<Actions["load"]>().mockResolvedValueOnce({ ok: false as const, status: 500, message: "boom" }).mockImplementation(() => new Promise(() => undefined));
    const acts = actions({ poll: vi.fn(async () => ok(job({ result: { sections: { policies: [], faqs: [fresh.id] }, agents: [], discarded: [] } }))), load });
    const { container } = section({ suggestions: [proposal(1)], acts });
    await user.click(screen.getByRole("button", { name: "Sugerir otra" }));
    await user.click(within(await screen.findByRole("alert")).getByRole("button", { name: "Reintentar" }));
    await waitFor(() => expect(container.querySelector("[data-slot='faq-suggestion-skeleton']")).not.toBeNull());
    expect(screen.getByRole("status")).toHaveTextContent("Pensando otra pregunta…");
    expect(acts.suggest).toHaveBeenCalledTimes(1);
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("3.6 y 3.12: pensando sin ninguna por confirmar, la lista solo lleva el esqueleto y pasa axe", async () => {
    const user = userEvent.setup();
    const { container } = section({ suggestions: [], acts: actions({ poll: vi.fn(() => new Promise<Result<QualityJob>>(() => undefined)) }) });
    await user.click(screen.getByRole("button", { name: "Sugerir una pregunta" }));
    await waitFor(() => expect(container.querySelector("[data-slot='faq-suggestion-skeleton']")).not.toBeNull());
    expect(screen.getByRole("heading", { name: "Por confirmar" })).toBeVisible();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("3.8: si no se puede ni empezar, también", async () => {
    const user = userEvent.setup();
    const acts = actions({ suggest: vi.fn(async () => ({ ok: false as const, status: 500, message: "boom" })) });
    section({ suggestions: [], acts });
    await user.click(screen.getByRole("button", { name: "Sugerir una pregunta" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos pensar otra pregunta.");
    expect(acts.poll).not.toHaveBeenCalled();
  });

  it("3.9: sin partida, lo dice con el texto de «Construcción y pruebas»", async () => {
    const user = userEvent.setup();
    const acts = actions({ suggest: vi.fn(async () => ({ ok: false as const, status: 402, message: "no", code: "build_budget_exhausted" })) });
    section({ suggestions: [proposal(1)], acts });
    await user.click(screen.getByRole("button", { name: "Sugerir otra" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Se acabó la partida «Construcción y pruebas» de este mes/);
  });

  it("3.5 y 3.11: sin ninguna por confirmar, «Sugerir una pregunta»; sin ficha, sin botón", () => {
    const { unmount } = section({ suggestions: [] });
    expect(screen.getByRole("button", { name: "Sugerir una pregunta" })).toBeVisible();
    expect(screen.queryByRole("heading", { name: /Por confirmar/ })).toBeNull();
    unmount();

    section({ suggestions: null });
    expect(screen.queryByRole("button", { name: /^Sugerir/ })).toBeNull();
  });

  it("las guardadas como sugeridas también cuentan y van delante", () => {
    const faqs: Faqs = { ...FAQS, items: [...FAQS.items, { id: "f0000000-0000-4000-8000-000000000002", q: "¿Aceptáis niños?", a: "Sí.", suggested: true }] };
    section({ suggestions: [proposal(1), proposal(2)], faqs });
    expect(screen.getByRole("heading", { name: "Por confirmar · 3" })).toBeVisible();
    expect(cardTitles()).toEqual(["¿Aceptáis niños?", "¿Pregunta 1?"]);
  });
});
