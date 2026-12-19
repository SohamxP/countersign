<script setup lang="ts">
import { Breadcrumbs, PageHeader } from "frappe-ui";

/** The pinned header with breadcrumbs, and the padded column under it. */
defineProps<{ crumbs: { label: string; route?: string }[] }>();
</script>

<template>
  <PageHeader>
    <Breadcrumbs data-no-scroll-top :items="crumbs" />
    <div class="flex items-center gap-2">
      <slot name="actions" />
    </div>
  </PageHeader>
  <div class="mx-auto flex w-full max-w-6xl flex-col gap-5 p-5">
    <slot />
  </div>
</template>
