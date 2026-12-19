<script setup lang="ts">
import { Badge } from "frappe-ui";
import type { DealState } from "../api/types";
import { STATES, THEMES } from "../lib/states";

defineProps<{ state: DealState }>();
</script>

<template>
  <Badge :label="STATES[state].label" :theme="THEMES[STATES[state].tone]" size="md" />
</template>
