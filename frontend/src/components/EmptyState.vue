<script setup lang="ts">
defineProps<{ title: string }>();
</script>

<template>
  <div class="flex flex-col items-center gap-1 px-4 py-10 text-center">
    <p class="text-base font-medium text-ink-gray-8">{{ title }}</p>
    <p class="text-p-sm text-ink-gray-5"><slot /></p>
  </div>
</template>
