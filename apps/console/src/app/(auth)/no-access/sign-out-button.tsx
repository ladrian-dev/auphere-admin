"use client";

import { useRouter } from "next/navigation";
import { toast } from "sonner";

import { Button } from "@nexus/ui";

import { useT } from "@/i18n/client";
import { signOutAction } from "@/lib/auth-actions";
import { settleAction } from "@/lib/settle-action";

export function SignOutButton() {
  const t = useT();
  const router = useRouter();
  return (
    <Button
      variant="ghost"
      onClick={async () => {
        // Sin respuesta, la cookie sigue ahí: no se finge que la sesión terminó (AU-5).
        const res = await settleAction(signOutAction());
        if (!res.ok) {
          toast.error(t("common.error.backend"));
          return;
        }
        router.replace("/login");
        router.refresh();
      }}
    >
      {t("shell.signOut")}
    </Button>
  );
}
