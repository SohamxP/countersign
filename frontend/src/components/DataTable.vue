<script setup lang="ts">
import { List } from "frappe-ui/list";

/**
 * A list in table form. Below `minWidth` it scrolls sideways and keeps its column widths.
 * The row inset is set once here, because the header and the rows both read it.
 */
defineProps<{ columns: string[]; minWidth: string; rowHeight?: number }>();
</script>

<template>
  <div class="overflow-x-auto">
    <List
      class="list-gap-6 list-row-px-4"
      :style="{ minWidth }"
      :columns="columns"
      :row-height="rowHeight"
    >
      <slot />
    </List>
  </div>
</template>
