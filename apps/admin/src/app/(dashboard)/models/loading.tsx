import { HeaderSkeleton, Skeleton } from "@nexus/ui";
import { ROUTER_PANEL_VISIBLE } from "@/lib/router-panel";

import { AgentDefaultSkeleton } from "./agent-default";
import { AgentSilenceSkeleton } from "./agent-silence";
import { DeploymentsTableSkeleton } from "./deployments-table";

/**
 * The page as it will be drawn: the header, the bar of states (36 px, one
 * row from `sm`), Auphere's default model for the agents (spec 065), the mode
 * of staying silent (spec 102) and the table with its own columns and rows of a model's
 * height — not a generic grid that jumps when the catalog arrives.
 */
export default function ModelsLoading() {
  return (
    <>
      <HeaderSkeleton label="Cargando" />
      <Skeleton className="h-9 w-full sm:w-md" />
      <AgentDefaultSkeleton />
      <AgentSilenceSkeleton />
      <DeploymentsTableSkeleton routerVisible={ROUTER_PANEL_VISIBLE} />
    </>
  );
}
