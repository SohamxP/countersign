<script setup lang="ts">
import { computed } from "vue";
import type { DealState } from "../api/types";
import { STEPS, dealProgress } from "../lib/states";

const BARS = { open: "bg-surface-gray-7", won: "bg-surface-green-7", ended: "bg-surface-red-7" };
const props = defineProps<{ state: DealState; hasCreator: boolean }>();
const progress = computed(() => dealProgress(props.state, props.hasCreator));
</script>

<template>
  <ol class="flex gap-1">
    <li
      v-for="(label, index) in STEPS"
      :key="label"
      class="flex flex-1 flex-col gap-2 text-sm"
      :class="index === progress.step ? 'font-medium text-ink-gray-9' : 'text-ink-gray-5'"
      :aria-current="index === progress.step ? 'step' : undefined"
    >
      <span
        class="h-1 rounded-full"
        :class="index <= progress.step ? BARS[progress.outcome] : 'bg-surface-gray-2'"
      />
      {{ label }}
    </li>
  </ol>
</template>
