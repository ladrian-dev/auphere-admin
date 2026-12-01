"use client";

import { Eye } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@nexus/ui";

import { ImpersonateForm } from "@/app/(dashboard)/partners/[id]/impersonate-form";

/**
 * Spec 087 (8.7) — «Ver como» on a ticket's partner card: the F5 overlay as it
 * already exists (audited, with a reason and a time limit), with the ticket as
 * the reason. Once open, the operator lands on the partner, where the banner
 * says it is active.
 */
export function ViewAsButton({ partnerId, partnerName, ticketRef }: { partnerId: string; partnerName: string; ticketRef: string }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger
        render={
          <Button variant="outline" size="sm" className="w-fit">
            <Eye aria-hidden="true" />
            Ver como {partnerName}
          </Button>
        }
      />
      <DialogContent className="max-h-svh overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Ver como {partnerName}</DialogTitle>
          <DialogDescription>
            Abre la impersonación auditada: sigues siendo tú, con un alcance de administración sobre este partner. No da acceso a su Soporte.
          </DialogDescription>
        </DialogHeader>
        <ImpersonateForm
          partnerId={partnerId}
          defaultReason={`Ticket ${ticketRef}`}
          onStarted={() => {
            setOpen(false);
            router.push(`/partners/${partnerId}`);
          }}
        />
      </DialogContent>
    </Dialog>
  );
}
