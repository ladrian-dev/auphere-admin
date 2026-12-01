import { Skeleton } from "@nexus/ui";

/**
 * Spec 087 (6.6) — the loading state of the inbox and of a ticket, shaped like
 * the final page (rail, filters and rows; timeline and side panel) so nothing
 * jumps when the data lands. No spinner.
 */
export function TicketInboxSkeleton() {
  return (
    <div role="status" aria-label="Cargando tickets" aria-busy="true" className="flex min-w-0 flex-col gap-6">
      <div className="flex flex-col gap-2 border-b border-border pb-6">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-4 w-2/3" />
      </div>
      <div className="grid min-w-0 gap-6 lg:grid-cols-[13rem_minmax(0,1fr)]">
        <div className="flex flex-col gap-2">
          {Array.from({ length: 10 }, (_, i) => (
            <Skeleton key={i} className="h-8 w-full" />
          ))}
        </div>
        <div className="flex min-w-0 flex-col gap-4">
          <div className="flex flex-wrap items-end gap-3">
            <Skeleton className="h-9 min-w-48 flex-1" />
            <Skeleton className="h-9 w-32" />
            <Skeleton className="h-9 w-32" />
            <Skeleton className="h-9 w-32" />
          </div>
          <div className="rounded-md border border-border bg-card">
            {Array.from({ length: 8 }, (_, i) => (
              <div key={i} data-slot="skeleton-row" className="flex h-12 items-center gap-4 border-b border-border px-4 last:border-b-0">
                <Skeleton className="h-3 w-4" />
                <Skeleton className="h-3 w-12" />
                <Skeleton className="h-4 min-w-0 flex-1" />
                <Skeleton className="hidden h-3 w-24 md:block" />
                <Skeleton className="h-3 w-20" />
                <Skeleton className="h-6 w-20 rounded-full" />
                <Skeleton className="size-6 rounded-full" />
              </div>
            ))}
          </div>
        </div>
      </div>
      <span className="sr-only">Cargando tickets</span>
    </div>
  );
}

export function TicketDetailSkeleton() {
  return (
    <div role="status" aria-label="Cargando el ticket" aria-busy="true" className="grid min-w-0 gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="flex min-w-0 flex-col gap-6">
        <div className="flex flex-col gap-2">
          <Skeleton className="h-3 w-40" />
          <Skeleton className="h-8 w-3/4" />
          <div className="flex gap-2">
            <Skeleton className="h-5 w-16 rounded-full" />
            <Skeleton className="h-5 w-32 rounded-full" />
          </div>
        </div>
        {Array.from({ length: 3 }, (_, i) => (
          <div key={i} className="flex gap-3">
            <Skeleton className="size-8 shrink-0 rounded-full" />
            <div className="flex min-w-0 flex-1 flex-col gap-2 rounded-md border border-border p-4">
              <Skeleton className="h-3 w-48" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-2/3" />
            </div>
          </div>
        ))}
        <Skeleton className="h-40 w-full" />
      </div>
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-3 rounded-md border border-border p-4">
          {Array.from({ length: 6 }, (_, i) => (
            <div key={i} className="grid grid-cols-[6rem_1fr] items-center gap-3">
              <Skeleton className="h-3 w-16" />
              <Skeleton className="h-8 w-full" />
            </div>
          ))}
        </div>
        <Skeleton className="h-48 w-full" />
      </div>
      <span className="sr-only">Cargando el ticket</span>
    </div>
  );
}
