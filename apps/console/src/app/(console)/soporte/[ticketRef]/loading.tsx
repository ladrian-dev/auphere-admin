import { Skeleton } from "@nexus/ui";

import { getT } from "@/i18n/server";
import { resolvePrincipal } from "@/lib/principal";

/**
 * Spec 087 (4.8): a ticket loads with the shape it will have — the title, the
 * conversation and the column of details — so nothing jumps when it arrives.
 */
export default async function Loading() {
  const resolution = await resolvePrincipal();
  const { t } = await getT(resolution.kind === "ok" ? resolution.principal.locale : undefined);
  return (
    <div role="status" aria-label={t("ui.loading")} className="flex min-w-0 flex-col gap-6">
      <div className="flex flex-col gap-3">
        <Skeleton className="h-4 w-20" />
        <div className="flex items-start gap-3">
          <Skeleton className="h-7 min-w-0 flex-1" />
          <Skeleton className="h-6 w-28 rounded-full" />
        </div>
      </div>
      <div className="grid min-w-0 gap-6 lg:grid-cols-[minmax(0,1fr)_18rem]">
        <div className="flex min-w-0 flex-col gap-4">
          {[0, 1].map((i) => (
            <div key={i} className="flex gap-3">
              <Skeleton className="size-8 shrink-0 rounded-full" />
              <Skeleton className="h-24 min-w-0 flex-1 rounded-lg" />
            </div>
          ))}
          <Skeleton className="h-36 rounded-lg" />
        </div>
        <div className="flex flex-col gap-3">
          <Skeleton className="h-24 rounded-lg" />
          <Skeleton className="h-20 rounded-lg" />
        </div>
      </div>
    </div>
  );
}
