import { describe, expect, it } from "vitest";

import { previousScreen, screenOf } from "../back-target";

/**
 * AU-8: «volver» lleva a la pantalla de la que se viene, sin salir de la
 * consola y sin contar un filtro o una pestaña como otra pantalla.
 */
const ORIGIN = "https://console.test";
const entries = (...paths: string[]) => paths.map((p, index) => ({ key: `k${index}`, index, url: `${ORIGIN}${p}` }));

describe("previousScreen", () => {
  it("vuelve a la pantalla anterior, aunque no sea el padre", () => {
    const list = entries("/schedules?client=flor", "/clients/flor/agents/a-1");
    expect(previousScreen(list, list[1]!, ORIGIN)).toBe("k0");
  });

  it("salta los filtros y las pestañas de la misma pantalla", () => {
    const list = entries("/usage", "/usage/alerts", "/usage/alerts?range=7d");
    expect(previousScreen(list, list[2]!, ORIGIN)).toBe("k0");
  });

  it("un canal abierto dentro del agente sí es otra pantalla", () => {
    const list = entries("/clients/flor/agents/a-1?tab=channels", "/clients/flor/agents/a-1?canal=c-9");
    expect(screenOf(new URL(list[1]!.url))).not.toBe(screenOf(new URL(list[0]!.url)));
    expect(previousScreen(list, list[1]!, ORIGIN)).toBe("k0");
  });

  it("nunca sale de la consola: el acceso o una primera entrada dejan el padre", () => {
    const list = entries("/clients/flor", "/login", "/clients/flor/agents/a-1");
    expect(previousScreen(list, list[2]!, ORIGIN)).toBeNull();
    const first = entries("/clients/flor/agents/a-1");
    expect(previousScreen(first, first[0]!, ORIGIN)).toBeNull();
  });
});
