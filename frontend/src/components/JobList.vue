<script setup lang="ts">
import { Badge } from "frappe-ui";
import type { Activity } from "../api/types";
import type { JobProgress } from "../jobs/useJobs";
import { agentLabel } from "../lib/agent";
import { ago, shortId } from "../lib/format";

const THEMES = { queued: "gray", running: "blue", completed: "green", failed: "red", unknown: "gray" } as const;
const BARS = { queued: "bg-surface-gray-7", running: "bg-surface-blue-7", completed: "bg-surface-green-7", failed: "bg-surface-red-7", unknown: "bg-surface-gray-4" };
const STEPS = ["queued", "running", "completed"];

withDefaults(defineProps<{ jobs: JobProgress[]; showDeal?: boolean }>(), { showDeal: true });

/** How many of the three segments a job has reached. */
function reached(status: JobProgress["status"]) {
  return status === "failed" ? STEPS.length : STEPS.indexOf(status) + 1;
}

function details(activity: Activity) {
  const tools = activity.tools.length ? activity.tools.join(", ") : "no tools";
  const tokens =
    activity.input_tokens == null && activity.output_tokens == null
      ? ""
      : ` · ${activity.input_tokens ?? "—"} in / ${activity.output_tokens ?? "—"} out tokens`;
  return `${agentLabel(activity)} · ${tools} · ${activity.latency_ms} ms${tokens}`;
}
</script>

<template>
  <ul class="flex flex-col divide-y divide-outline-gray-2">
    <li v-for="job in jobs" :key="job.jobId" class="flex flex-col gap-2 py-3 first:pt-0 last:pb-0">
      <div class="flex items-center gap-2">
        <span class="flex-1 text-base font-medium text-ink-gray-9">{{ job.label }}</span>
        <Badge :label="job.status" :theme="THEMES[job.status]" />
        <span class="w-24 shrink-0 text-right text-sm text-ink-gray-5">{{ ago(job.startedAt) }}</span>
      </div>
      <div class="flex gap-1" role="img" :aria-label="`Job ${job.status}`">
        <span
          v-for="(step, index) in STEPS"
          :key="step"
          class="h-1 flex-1 rounded-full"
          :class="[
            index < reached(job.status) ? BARS[job.status] : 'bg-surface-gray-2',
            job.status === 'running' && index === 1 ? 'animate-pulse' : '',
          ]"
        />
      </div>
      <RouterLink v-if="showDeal" class="text-sm text-ink-gray-6 underline" :to="`/deals/${job.dealId}`">
        Deal {{ shortId(job.dealId) }}
      </RouterLink>
      <div
        v-for="(activity, index) in job.result?.activity"
        :key="index"
        class="rounded-2 bg-surface-gray-1 px-3 py-2"
      >
        <p class="text-p-base text-ink-gray-8">{{ activity.summary }}</p>
        <p class="text-sm text-ink-gray-5">{{ details(activity) }}</p>
      </div>
    </li>
  </ul>
</template>
