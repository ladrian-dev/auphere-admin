import { describe, expect, it } from "vitest";

import { completedByClient, reasonLink } from "../agenda-model";

/**
 * Spec 097, H4 (requisito 12): the agent's card takes the partner to what is
 * missing. The team and the places of tables mode are no longer the client's
 * to complete: the partner sets them up in Negocio › Equipo and › Reservas.
 */
const REF = "client-a-1";

describe("where each missing piece is completed", () => {
  it("no_staff goes to Negocio › Equipo", () => {
    expect(reasonLink(REF, "no_staff")).toEqual({
      href: `/clients/${REF}/business#business-team`,
      label: "agenda.notReady.toTeam",
    });
  });

  it("no_capacity goes to Negocio › Reservas", () => {
    expect(reasonLink(REF, "no_capacity")).toEqual({
      href: `/clients/${REF}/business#business-reservas`,
      label: "agenda.notReady.toReservas",
    });
  });

  it("no longer says the client completes the team or the places", () => {
    expect(completedByClient("no_staff")).toBe(false);
    expect(completedByClient("no_capacity")).toBe(false);
  });

  it("what it already linked stays as it was", () => {
    expect(reasonLink(REF, "reservas_off")?.href).toBe(`/clients/${REF}/access`);
    expect(reasonLink(REF, "hours_missing")?.href).toBe(`/clients/${REF}/business#business-hours`);
    expect(reasonLink(REF, "no_services")?.href).toBe(`/clients/${REF}/business#business-services`);
    expect(reasonLink(REF, "something_new")).toBeNull();
  });
});
