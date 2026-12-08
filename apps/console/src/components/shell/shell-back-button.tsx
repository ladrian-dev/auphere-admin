"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";

import { cn } from "@nexus/ui";

import { useT } from "@/i18n/client";

import { goBack, useBackTarget } from "./back-target";
import { useCrumbNames } from "./crumb-names";
import { crumbsFor, type CrumbLabel } from "./crumbs-v2";

/**
 * Volver, además de las migas (Andrés, 2026-10-28): un botón redondo de
 * vidrio, junto al título de la página. En una pantalla de primer nivel no hay
 * a dónde volver y no sale.
 *
 * Lleva a la pantalla de la que se viene, como el botón «atrás» de iOS
 * (`back-target.ts`). Si no se viene de otra pantalla de la consola (un enlace
 * de fuera, una pestaña nueva, una recarga), lleva a la miga anterior. Sigue
 * siendo un enlace a esa miga, para abrirlo en otra pestaña y para quien no
 * tiene JavaScript. AU-8 (2026-12-07) cambió la decisión del 2026-10-28, que
 * iba siempre a la miga: desde Rutinas a un agente, volver acababa en la
 * pestaña Agentes de su cliente.
 */
export function ShellBackButton({ className }: { className?: string }) {
  const t = useT();
  const pathname = usePathname();
  const search = useSearchParams();
  const names = useCrumbNames();
  const target = useBackTarget();
  const crumbs = crumbsFor(pathname, names, search);
  const parent = [...crumbs].reverse().find((c, i) => i > 0 && c.href) ?? null;
  if (crumbs.length < 2 || !parent?.href) return null;
  const text = (label: CrumbLabel) => ("text" in label ? label.text : t(label.key, label.vars));
  return (
    <Link
      href={parent.href}
      onClick={(event) => {
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        if (goBack()) event.preventDefault();
      }}
      aria-label={target ? t("shell.backPrevious") : t("shell.back", { name: text(parent.label) })}
      className={cn(
        "glass grid size-9 shrink-0 place-items-center rounded-full text-foreground ring-1 ring-foreground/10 transition-transform duration-(--duration-hover) outline-none hover:-translate-x-px focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none",
        className,
      )}
    >
      <ArrowLeft aria-hidden="true" className="size-4" />
    </Link>
  );
}
