<script setup lang="ts" generic="T">
import { ErrorMessage, LoadingText } from "frappe-ui";
import { describeError } from "../api/client";

/** One place for a query's loading and failure states. */
defineProps<{ query: { data: T | undefined; error: unknown; isPending: boolean } }>();
defineSlots<{ default(props: { data: T }): unknown }>();
</script>

<template>
  <slot v-if="query.data !== undefined" :data="query.data" />
  <LoadingText v-else-if="query.isPending" class="p-4" text="Loading" />
  <ErrorMessage v-else class="p-4" :message="describeError(query.error)" />
</template>
