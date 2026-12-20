<script setup lang="ts">
import { computed } from "vue";
import EmptyState from "../components/EmptyState.vue";
import JobList from "../components/JobList.vue";
import PageBody from "../components/PageBody.vue";
import SectionCard from "../components/SectionCard.vue";
import { useAiMode } from "../jobs/useAiMode";
import { isActive, useJobs } from "../jobs/useJobs";

const jobs = useJobs();
const mode = useAiMode();

const NOTES = {
  scripted: "The backend is in scripted mode: fixed fixture replies, no AI model.",
  live: "Live inference is enabled. Each run shows the model when reported.",
  unknown: "",
};
const active = computed(() => jobs.value.filter(isActive));
const finished = computed(() => jobs.value.filter((job) => !isActive(job)));
</script>

<template>
  <PageBody :crumbs="[{ label: 'Agent activity' }]">
    <p class="text-p-base text-ink-gray-6">
      Jobs started in this browser session, with what the agent did in each. {{ NOTES[mode] }}
    </p>
    <SectionCard v-if="!jobs.length" title="Jobs">
      <EmptyState title="No jobs yet">Reading an email or a reply starts an agent job.</EmptyState>
    </SectionCard>
    <SectionCard v-if="active.length" title="In progress">
      <JobList :jobs="active" />
    </SectionCard>
    <SectionCard v-if="finished.length" title="Finished">
      <JobList :jobs="finished" />
    </SectionCard>
  </PageBody>
</template>
