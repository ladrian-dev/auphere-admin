import { describe, expect, it } from "vitest";

import { PERMISSIONS, can } from "../permissions";

/**
 * The console's copy of the role → permission map must match the API's
 * (``core/console_auth.py``). This snapshot is the API map; if either side
 * changes, update BOTH in the same PR.
 */
const API_MAP: Record<string, string[]> = {
  "partner:read": ["owner", "admin", "builder", "analyst", "billing"],
  "clients:read": ["owner", "admin", "builder", "analyst"],
  "clients:write": ["owner", "admin", "builder"],
  "clients:delete": ["owner", "admin"],
  "agents:read": ["owner", "admin", "builder", "analyst"],
  "agents:write": ["owner", "admin", "builder"],
  // Spec 082 — rutinas, apagadas en main el 2026-12-04: la fila se queda, sin
  // ningún rol. Encenderlas es devolverles los de agents:read/write.
  "schedules:read": [],
  "schedules:write": [],
  "channels:read": ["owner", "admin", "builder", "analyst"],
  "channels:write": ["owner", "admin", "builder"],
  "conversations:read": ["owner", "admin", "builder", "analyst"],
  "usage:read": ["owner", "admin", "builder", "analyst", "billing"],
  "audit:read": ["owner", "admin", "analyst"],
  "workstation:read": ["owner", "admin", "builder", "analyst"],
  "workstation:pair": ["owner", "admin", "builder"],
  "workstation:write": ["owner", "admin"],
  "team:read": ["owner", "admin", "builder", "analyst", "billing"],
  "team:manage": ["owner", "admin"],
  "keys:read": ["owner", "admin", "builder"],
  "keys:manage": ["owner", "admin"],
  "billing:read": ["owner", "billing"],
  "billing:manage": ["owner", "billing"],
  "playground:run": ["owner", "admin", "builder"],
  "usage:manage": ["owner", "admin"],
  "usage:write": ["owner", "admin"],
  "knowledge:read": ["owner", "admin", "builder", "analyst"],
  "knowledge:write": ["owner", "admin", "builder"],
  "playbook:read": ["owner", "admin", "builder", "analyst"],
  "playbook:write": ["owner", "admin"],
  "companion:use": ["owner", "admin", "builder"],
  "teammates:use": ["owner", "admin", "builder"],
  "teammates:policy": ["owner", "admin"],
  "client_access:manage": ["owner", "admin"],
};

describe("permission map", () => {
  it("matches the API map exactly", () => {
    expect(PERMISSIONS).toEqual(API_MAP);
  });
  it("admin has everything but billing; billing nothing operational", () => {
    expect(can("admin", "clients:delete")).toBe(true);
    expect(can("admin", "billing:read")).toBe(false);
    expect(can("billing", "clients:read")).toBe(false);
    expect(can("billing", "usage:read")).toBe(true);
    expect(can("analyst", "agents:write")).toBe(false);
  });
  it("pairing a machine is for those who use the teammates, archiving any is for admins", () => {
    expect(can("builder", "workstation:pair")).toBe(true);
    expect(can("analyst", "workstation:pair")).toBe(false);
    expect(can("builder", "workstation:write")).toBe(false);
  });
  it("opening the client's console is for owners and admins, not for whoever edits clients (spec 056, 3.2)", () => {
    expect(can("owner", "client_access:manage")).toBe(true);
    expect(can("admin", "client_access:manage")).toBe(true);
    expect(can("builder", "client_access:manage")).toBe(false);
    expect(can("builder", "clients:write")).toBe(true);
    expect(can("client", "client_access:manage")).toBe(false);
  });
});
