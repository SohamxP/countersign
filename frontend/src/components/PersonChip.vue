<script setup lang="ts">
import { Avatar } from "frappe-ui";
import { words } from "../lib/format";

/** Avatar and readable name for a creator identifier. */
defineProps<{ id: string | null }>();
</script>

<template>
  <span v-if="id" class="flex min-w-0 items-center gap-2" :title="id">
    <Avatar :label="words(id)" size="md" />
    <span class="truncate text-ink-gray-8">{{ words(id) }}</span>
  </span>
  <span v-else class="text-ink-gray-5">Not matched yet</span>
</template>
