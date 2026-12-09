import type { MessageKey } from "@/i18n/messages";

import { NAV } from "./nav";

/**
 * Spec 047 (R47.1; `01` §1.4) — las migas de la consola nueva, como función
 * pura de la ruta. El último elemento nunca es un enlace (`href: null`).
 *
 * Los nombres (un cliente, un agente, un canal) los anuncia su página con
 * `<CrumbName>`; mientras no llegan, la miga del cliente usa su referencia
 * (que el partner eligió y reconoce) y la del agente, la palabra «Agente».
 * Un uuid nunca sale en pantalla.
 *
 * Un cliente se lee «Clientes › {cliente}» en todas sus pestañas; un agente,
 * «Clientes › {cliente} › {agente}», y pulsar el cliente lleva a su pestaña
 * Agentes, de donde se viene.
 *
 * Una rutina se lee «Rutinas › {cliente} › {rutina}»: vive dentro de un
 * cliente, que viaja en `?client=` (spec 082, 14.2), y por eso estas migas
 * leen también la consulta.
 */
export type CrumbLabel = { key: MessageKey; vars?: Record<string, string> } | { text: string };
export type Crumb = { href: string | null; label: CrumbLabel };

/**
 * Las secciones de primer nivel y su nombre: las del menú (`NAV`), sacadas de
 * él para que una sección nueva no se quede sin migas (Rutinas se quedó, AU-8,
 * 2026-12-07), y las que no están en el menú. Inicio y Clientes van aparte.
 */
const OFF_MENU: Record<string, MessageKey> = {
  // Rutinas está en el menú de develop, pero main la saca de él mientras está
  // apagada (d7350401) y sus pantallas siguen ahí: sus migas no dependen del menú.
  schedules: "nav.schedules",
  notifications: "notif.title",
  // Spec 087: Soporte, y dentro un ticket por su AU-n.
  soporte: "support.page.title",
};
const SECTION: Record<string, MessageKey> = {
  ...Object.fromEntries(
    NAV.flatMap((group) => group.items)
      .filter((item) => /^\/[^/]+$/.test(item.href) && item.href !== "/clients")
      .map((item) => [item.href.slice(1), item.labelKey]),
  ),
  ...OFF_MENU,
};

/** Subpáginas con nombre propio dentro de una sección. */
const SUBPAGE: Record<string, Record<string, MessageKey>> = {
  usage: { alerts: "shell.crumbs.usageAlerts", repartir: "money.migration.title" },
};

function decode(segment: string): string {
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

function lastIsHere(crumbs: Crumb[]): Crumb[] {
  const last = crumbs[crumbs.length - 1];
  if (last) crumbs[crumbs.length - 1] = { ...last, href: null };
  return crumbs;
}

/** La clave con la que el detalle de una rutina anuncia su nombre. */
export function scheduleCrumb(id: string): string {
  return `rutina@${id}`;
}

export function crumbsFor(
  pathname: string,
  names: Readonly<Record<string, string>>,
  search?: Pick<URLSearchParams, "get"> | null,
): Crumb[] {
  const segments = pathname.split("/").filter(Boolean);
  const [first, ...rest] = segments;
  if (!first) return [{ href: null, label: { key: "nav.home" } }];

  if (first === "clients") {
    const out: Crumb[] = [{ href: "/clients", label: { key: "nav.clients" } }];
    const [ref, tab, agentId, sub, channelId] = rest;
    if (!ref) return lastIsHere(out);
    if (ref === "new") return lastIsHere([...out, { href: null, label: { key: "shell.crumbs.newClient" } }]);
    const base = `/clients/${ref}`;
    const client: CrumbLabel = { text: names[decode(ref)] ?? decode(ref) };
    if (tab !== "agents" || !agentId) return lastIsHere([...out, { href: base, label: client }]);

    out.push({ href: `${base}/agents`, label: client });
    const agentName = names[decode(agentId)];
    // Spec 047 (63.1): la configuración de un canal dentro del agente (`?canal=`)
    // anuncia su número; el agente vuelve a su pestaña Canales.
    const openChannel = !sub ? names[`canal@${decode(agentId)}`] : undefined;
    out.push({
      href: openChannel ? `${base}/agents/${agentId}?tab=channels` : `${base}/agents/${agentId}`,
      label: agentName ? { text: agentName } : { key: "shell.crumbs.agent" },
    });
    if (openChannel) out.push({ href: null, label: { key: "shell.crumbs.channel", vars: { name: openChannel } } });
    if (sub === "channels" && channelId) {
      const channel = names[decode(channelId)];
      out.push({
        href: null,
        label: channel ? { key: "shell.crumbs.channel", vars: { name: channel } } : { key: "shell.crumbs.channelUnnamed" },
      });
    }
    return lastIsHere(out);
  }

  const section = SECTION[first];
  if (!section) return [];
  const out: Crumb[] = [{ href: `/${first}`, label: { key: section } }];
  if (first === "schedules") {
    const client = search?.get("client");
    if (!client) return lastIsHere(out);
    out.push({ href: `/schedules?client=${encodeURIComponent(client)}`, label: { text: names[client] ?? client } });
    const id = rest[0];
    if (id) out.push({ href: null, label: names[scheduleCrumb(decode(id))] ? { text: names[scheduleCrumb(decode(id))]! } : { key: "shell.crumbs.schedule" } });
    return lastIsHere(out);
  }
  if (first === "soporte" && rest[0]) return lastIsHere([...out, { href: null, label: { text: decode(rest[0]) } }]);
  const subpage = rest[0] ? SUBPAGE[first]?.[rest[0]] : undefined;
  if (subpage) out.push({ href: null, label: { key: subpage } });
  return lastIsHere(out);
}
