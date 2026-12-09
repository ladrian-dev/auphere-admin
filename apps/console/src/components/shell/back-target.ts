"use client";

import { useSyncExternalStore } from "react";

import { crumbsFor } from "./crumbs-v2";

/**
 * AU-8 (2026-12-07): «volver» lleva a la pantalla de la que se viene, no a un
 * padre fijo. Desde Rutinas a un agente, volver es volver a Rutinas, no a la
 * pestaña Agentes de su cliente.
 *
 * La entrada a la que se vuelve sale de la Navigation API (`navigation.entries()`),
 * que solo lista las entradas de este mismo origen: llegar por un enlace de
 * fuera, abrir en una pestaña nueva o recargar no deja una pantalla anterior, y
 * entonces «volver» es el enlace al padre de siempre. Un navegador sin esa API,
 * igual.
 *
 * Tres reglas:
 * - nunca se sale de la consola: una entrada que no es una pantalla con migas
 *   (el acceso, `/connect`, un pago) corta la búsqueda;
 * - un filtro o una pestaña no es otra pantalla: se salta;
 * - un canal abierto dentro de su agente (`?canal=`) sí lo es, porque tiene su miga.
 */
type HistoryEntry = { key: string; index: number; url: string | null };

type NavigationLike = {
  entries(): HistoryEntry[];
  currentEntry: HistoryEntry | null;
  traverseTo(key: string): unknown;
  addEventListener(type: "currententrychange", listener: () => void): void;
  removeEventListener(type: "currententrychange", listener: () => void): void;
};

function navigationApi(): NavigationLike | null {
  if (typeof window === "undefined") return null;
  const nav = (window as unknown as { navigation?: Partial<NavigationLike> }).navigation;
  return nav && typeof nav.entries === "function" && typeof nav.traverseTo === "function" ? (nav as NavigationLike) : null;
}

/** Qué pantalla es una dirección: su ruta, y el canal abierto si lo hay. */
export function screenOf(url: URL): string {
  const canal = url.searchParams.get("canal");
  return canal ? `${url.pathname}?canal=${canal}` : url.pathname;
}

/** Una pantalla de la consola es una que tiene migas. */
export function isConsoleScreen(url: URL): boolean {
  return crumbsFor(url.pathname, {}, url.searchParams).length > 0;
}

/**
 * La clave de la entrada a la que vuelve «volver»: la más cercana hacia atrás
 * que sea otra pantalla de la consola. `null`: no hay, y se va al padre.
 */
export function previousScreen(entries: readonly HistoryEntry[], current: HistoryEntry, origin: string): string | null {
  if (!current.url) return null;
  const here = screenOf(new URL(current.url));
  for (let i = current.index - 1; i >= 0; i -= 1) {
    const entry = entries[i];
    if (!entry?.url) return null;
    const url = new URL(entry.url);
    if (url.origin !== origin || !isConsoleScreen(url)) return null;
    if (screenOf(url) !== here) return entry.key;
  }
  return null;
}

function readTarget(): string | null {
  const nav = navigationApi();
  const current = nav?.currentEntry;
  if (!nav || !current) return null;
  return previousScreen(nav.entries(), current, window.location.origin);
}

function subscribe(onChange: () => void) {
  const nav = navigationApi();
  if (!nav) return () => {};
  nav.addEventListener("currententrychange", onChange);
  return () => nav.removeEventListener("currententrychange", onChange);
}

/** La pantalla anterior de la consola, si la hay (en el servidor, nunca). */
export function useBackTarget(): string | null {
  return useSyncExternalStore(subscribe, readTarget, () => null);
}

/** Vuelve a la pantalla anterior si la hay; `false`: no la hay y manda el enlace. */
export function goBack(): boolean {
  const key = readTarget();
  if (!key) return false;
  void navigationApi()?.traverseTo(key);
  return true;
}
