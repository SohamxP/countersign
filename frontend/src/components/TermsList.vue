<script setup lang="ts">
import { computed } from "vue";
import type { CampaignTerms } from "../api/types";
import { date, money } from "../lib/format";

const MISSING = "Not stated";
const props = defineProps<{ terms: CampaignTerms }>();

const rows = computed(() => [
  ["Gross budget", money(props.terms.budget, props.terms.currency)],
  ["Deliverables", props.terms.deliverables?.join(", ") ?? MISSING],
  ["Deadline", props.terms.deadline ? `${date(props.terms.deadline)} UTC` : MISSING],
  ["Payment", props.terms.payment_terms ?? MISSING],
  ["Usage rights", props.terms.usage_rights ?? MISSING],
  ["Exclusivity", exclusivity(props.terms.exclusivity_days)],
]);

function exclusivity(days: number | null) {
  if (days == null) return MISSING;
  return days === 0 ? "None" : `${days} days`;
}
</script>

<template>
  <dl class="flex flex-col gap-2.5 text-base">
    <div v-for="[label, value] in rows" :key="label" class="flex gap-3">
      <dt class="w-28 shrink-0 text-ink-gray-5">{{ label }}</dt>
      <dd :class="value === MISSING ? 'text-ink-gray-4' : 'font-medium text-ink-gray-8'">
        {{ value }}
      </dd>
    </div>
  </dl>
</template>
