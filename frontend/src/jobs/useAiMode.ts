import { computed } from "vue";
import { aiModeOf } from "../lib/agent";
import { useJobs } from "./useJobs";

/** Scripted or live, read from the newest agent run this session has seen. */
export function useAiMode() {
  const jobs = useJobs();
  return computed(() => aiModeOf(jobs.value.flatMap((job) => job.result?.activity ?? [])));
}
