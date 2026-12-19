<script setup lang="ts">
/** A titled card. `flush` lets lists and tables run edge to edge. */
defineProps<{ title: string; note?: string | number | null; flush?: boolean }>();
</script>

<template>
  <section class="min-w-0 rounded-5 border border-outline-gray-2 bg-surface-base">
    <header class="flex items-center gap-3 border-b border-outline-gray-2 px-4 py-3">
      <h2 class="flex-1 text-base font-semibold text-ink-gray-9">{{ title }}</h2>
      <span v-if="note" class="text-sm text-ink-gray-5">{{ note }}</span>
      <slot name="actions" />
    </header>
    <div :class="flush ? '' : 'flex flex-col gap-4 p-4'">
      <slot />
    </div>
  </section>
</template>
