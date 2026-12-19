<script setup lang="ts">
import { computed } from "vue";
import type { DealState } from "../api/types";
import { STEPS, dealProgress } from "../lib/states";

const BARS = { open: "bg-surface-gray-10", won: "bg-surface-green-7", ended: "bg-surface-red-7" };
const props = defineProps<{ state: DealState; hasCreator: boolean }>();
const progress = computed(() => dealProgress(props.state, props.hasCreator));
</script>

<template>
  <ol class="flex gap-1">
    <li
      v-for="(label, index) in STEPS"
      :key="label"
      class="label-mono flex flex-1 flex-col gap-2"
      :class="[
        index === progress.step ? 'font-medium !text-ink-gray-9' : '!text-ink-gray-5',
        // Keeps a long label inside the card when its segment is at the right edge.
        index >= STEPS.length / 2 ? 'max-md:items-end' : '',
      ]"
      :aria-current="index === progress.step ? 'step' : undefined"
    >
      <span
        class="h-1 w-full rounded-full"
        :class="index <= progress.step ? BARS[progress.outcome] : 'bg-surface-gray-2'"
      />
      <!-- Five labels do not fit a phone, so only the current one shows there. -->
      <span :class="index === progress.step ? 'whitespace-nowrap' : 'max-md:sr-only'">{{ label }}</span>
    </li>
  </ol>
</template>
