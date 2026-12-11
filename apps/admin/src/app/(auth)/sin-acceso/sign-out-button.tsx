"use client";

import { useRouter } from "next/navigation";
import { useTransition } from "react";
import { toast } from "sonner";

import { Button } from "@nexus/ui";
import { settleAction } from "@/lib/settle-action";

import { logoutAction } from "../login/actions";

/** Cierra la sesión y vuelve al login, como «Cerrar sesión» del menú. */
export function SignOutButton() {
  const router = useRouter();
  const [pending, startTransition] = useTransition();

  return (
    <Button
      type="button"
      disabled={pending}
      onClick={() =>
        startTransition(async () => {
          // Without an answer the cookie is still there: the session is not over.
          const res = await settleAction(logoutAction());
          if (!res.ok) {
            toast.error(res.error);
            return;
          }
          router.replace("/login");
          router.refresh();
        })
      }
    >
      {pending ? "Cerrando sesión…" : "Cerrar sesión"}
    </Button>
  );
}
