import type { IngestAccepted } from "../api/types";

const STORAGE_KEY = "dealpilot.jobs";

export interface TrackedJob {
  jobId: string;
  dealId: string;
  label: string;
  startedAt: string;
}

type Listener = () => void;

/**
 * The backend has no job list endpoint, so the tab remembers the jobs it started.
 * Jobs started elsewhere, such as the background recovery scan, do not appear.
 */
export class JobStore {
  private jobs: TrackedJob[] = this.load();
  private listeners = new Set<Listener>();

  track(receipt: IngestAccepted, label: string) {
    // A replayed event returns the original receipt.
    if (this.jobs.some((job) => job.jobId === receipt.job_id)) return;
    const job = {
      jobId: receipt.job_id,
      dealId: receipt.deal_id,
      label,
      startedAt: new Date().toISOString(),
    };
    this.replace([job, ...this.jobs]);
  }

  clear() {
    this.replace([]);
  }

  snapshot = () => this.jobs;

  subscribe = (listener: Listener) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  private replace(jobs: TrackedJob[]) {
    this.jobs = jobs;
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(jobs));
    this.listeners.forEach((listener) => listener());
  }

  private load(): TrackedJob[] {
    try {
      return JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? "[]");
    } catch {
      return [];
    }
  }
}

export const jobStore = new JobStore();
