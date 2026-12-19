import { useQueries } from "@tanstack/vue-query";
import { computed, onScopeDispose, shallowRef } from "vue";
import { refreshData } from "../api/queries";
import type { JobState, JobStatus } from "../api/types";
import { session } from "../session";
import { jobStore, type TrackedJob } from "./JobStore";

const POLL_MS = 1000;

export interface JobProgress extends TrackedJob {
  status: JobState | "unknown";
  result?: JobStatus;
}

/** Polls every unfinished job and refreshes deal data when one finishes. */
export function useJobs() {
  const tracked = useTrackedJobs();
  const results = useQueries({
    queries: computed(() =>
      tracked.value.map((job) => ({
        queryKey: ["job", job.jobId],
        queryFn: () => fetchJob(job.jobId),
        staleTime: Infinity,
        retry: 1,
        refetchInterval: (query: { state: { data?: JobStatus; status: string } }) =>
          query.state.status === "error" || isFinished(query.state.data?.status) ? false : POLL_MS,
      })),
    ),
  });
  return computed<JobProgress[]>(() =>
    tracked.value.map((job, index) => {
      const result = results.value[index]?.data;
      const failed = results.value[index]?.isError;
      return { ...job, result, status: result?.status ?? (failed ? "unknown" : "queued") };
    }),
  );
}

export function isActive(job: JobProgress) {
  return job.status === "queued" || job.status === "running";
}

function useTrackedJobs() {
  const jobs = shallowRef(jobStore.snapshot());
  onScopeDispose(jobStore.subscribe(() => (jobs.value = jobStore.snapshot())));
  return jobs;
}

async function fetchJob(jobId: string) {
  const result = await session.api.job(jobId);
  if (isFinished(result.status)) refreshData();
  return result;
}

function isFinished(status?: JobState) {
  return status === "completed" || status === "failed";
}
