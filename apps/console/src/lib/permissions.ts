/**
 * The role → permission map, mirrored from ``core/console_auth.py``. The
 * API is the authority (``GET /console/me`` returns the resolved list);
 * this copy only decides what to RENDER before the first backend call.
 * A drift is caught by ``lib/__tests__/permissions.test.ts``.
 *
 * Pure module (no server-only) so nav and tests can import it.
 */
export type Role = "owner" | "admin" | "builder" | "analyst" | "billing";

export const PERMISSIONS = {
  "partner:read": ["owner", "admin", "builder", "analyst", "billing"],
  "clients:read": ["owner", "admin", "builder", "analyst"],
  "clients:write": ["owner", "admin", "builder"],
  "clients:delete": ["owner", "admin"],
  "agents:read": ["owner", "admin", "builder", "analyst"],
  "agents:write": ["owner", "admin", "builder"],
  // Spec 082 — rutinas. Los mismos roles que escribir agentes.
  // Spec 082: rutinas apagadas en main (2026-12-04). Sin roles aquí y sin
  // roles en la API; se encienden devolviendo los de agents:read/write.
  "schedules:read": [],
  "schedules:write": [],
  "channels:read": ["owner", "admin", "builder", "analyst"],
  "channels:write": ["owner", "admin", "builder"],
  "conversations:read": ["owner", "admin", "builder", "analyst"],
  "usage:read": ["owner", "admin", "builder", "analyst", "billing"],
  "audit:read": ["owner", "admin", "analyst"],
  // Puesto de trabajo en la máquina del partner (spec 001). Escribir NO lo
  // tiene el builder: añadir un ejecutable es una decisión de seguridad.
  "workstation:read": ["owner", "admin", "builder", "analyst"],
  // Emparejar la propia máquina (spec 002): quien usa a los teammates.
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
  // The console Companion (CO-01). Same three roles as `playground:run`:
  // it spends the partner's LLM budget and, from CO-04, it writes — through
  // the very same `/console/*` routers, so an analyst still gets the
  // router's 403 for anything it may not do.
  "companion:use": ["owner", "admin", "builder"],
  // Spec 003 — usar teammates es de quien usa el Companion; el techo de la
  // política de ejecución local lo ponen owner y admin.
  "teammates:use": ["owner", "admin", "builder"],
  "teammates:policy": ["owner", "admin"],
  // Spec 056 (requisito 3, D4): abrir la consola al cliente e invitar a sus
  // personas. Solo owner y admin, no quien edita clientes (`clients:write`).
  "client_access:manage": ["owner", "admin"],
} as const satisfies Record<string, readonly Role[]>;

export type Permission = keyof typeof PERMISSIONS;

/**
 * Spec 030: la persona de un cliente tiene `role: "client"` y **ningún**
 * permiso del partner. Se acepta aquí para que cualquier `can()` que la
 * reciba responda `false` en vez de obligar a tipar dos veces cada página:
 * su único permiso son los módulos de su cliente (`ClientPrincipal.modules`).
 */
export function can(role: Role | "client", permission: Permission): boolean {
  return (PERMISSIONS[permission] as readonly string[]).includes(role);
}
