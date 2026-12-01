"use client";

import { LifeBuoy } from "lucide-react";

import { Button, cn } from "@nexus/ui";

import { useT } from "@/i18n/client";

import { useSupport } from "./support-context";

/**
 * Spec 087 (1.1, 1.2): the life buoy in the top bar, between the theme and the
 * bell. It opens «Nuevo ticket» on top of whatever view is showing. A dot, with
 * no number (the number is the bell's), when Auphere replied and this person
 * has not read it: with no e-mail (D6), the dot and the bell are the notice.
 *
 * Nothing outside a partner's console: a client's person has no Soporte (D3).
 */
export function SupportButton({ unread: forced, className }: { unread?: boolean; className?: string }) {
  const t = useT();
  const support = useSupport();
  if (!support) return null;
  const unread = forced ?? support.unread > 0;
  const label = t(unread ? "support.button.unread" : "support.button");
  return (
    <Button
      type="button"
      variant="outline"
      size="icon-sm"
      className={cn("relative", className)}
      aria-label={label}
      title={label}
      onClick={() => support.openNewTicket()}
    >
      <LifeBuoy className="size-4" aria-hidden="true" />
      {unread ? (
        <span
          data-slot="support-unread"
          aria-hidden="true"
          className="absolute -top-1 -right-1 size-3 rounded-full bg-primary ring-2 ring-background"
        />
      ) : null}
    </Button>
  );
}
