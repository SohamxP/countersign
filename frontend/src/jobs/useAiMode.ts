import { useQuery } from "@tanstack/vue-query";
import { computed } from "vue";
import { ApiClient } from "../api/client";
import type { AiMode } from "../lib/agent";

/** Configuration is independent of the current workspace and previous jobs. */
export function useAiMode() {
  const { data } = useQuery({
    queryKey: ["backend-mode"],
    queryFn: ApiClient.aiMode,
    staleTime: 30_000,
    refetchInterval: 60_000,
    retry: 1,
  });
  return computed<AiMode>(() => data.value ?? "unknown");
}
