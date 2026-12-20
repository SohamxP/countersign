<script setup lang="ts">
import { Breadcrumbs, PageHeader } from "frappe-ui";

/** The pinned header with breadcrumbs, and the padded column under it. */
defineProps<{ crumbs: { label: string; route?: string }[] }>();
</script>

<template>
  <PageHeader>
    <!-- Same width and centring as the column below, so the title sits over it. -->
    <div class="mx-auto flex w-full max-w-[69.5rem] items-center justify-between gap-2">
      <Breadcrumbs data-no-scroll-top :items="crumbs" />
      <div class="flex shrink-0 items-center gap-2">
        <slot name="actions" />
      </div>
    </div>
  </PageHeader>
  <div class="mx-auto flex w-full max-w-6xl flex-col gap-5 px-3 py-5 sm:px-5">
    <slot />
  </div>
</template>
