<script setup lang="ts">
import { ListCell, ListHeader, ListHeaderCell, ListRow } from "frappe-ui/list";
import { useDealViews } from "../api/queries";
import type { DealSummary } from "../api/types";
import { ago, money } from "../lib/format";
import { useDealNames } from "../lib/useDealNames";
import DataTable from "./DataTable.vue";
import PersonChip from "./PersonChip.vue";
import StateBadge from "./StateBadge.vue";

const COLUMNS = ["minmax(0,2fr)", "minmax(0,1.3fr)", "7rem", "11rem", "8rem"];

const props = defineProps<{ deals: DealSummary[] }>();
const nameOf = useDealNames();
// The list endpoint has no amounts, so read each deal for its budget.
const views = useDealViews(() => props.deals.map((deal) => deal.id));

function value(dealId: string) {
  const terms = views.value.get(dealId)?.campaign_terms;
  return terms?.budget ? money(terms.budget, terms.currency) : "–";
}
</script>

<template>
  <DataTable :columns="COLUMNS" min-width="52rem">
    <ListHeader>
      <ListHeaderCell>Deal</ListHeaderCell>
      <ListHeaderCell>Creator</ListHeaderCell>
      <ListHeaderCell class="justify-end">Value</ListHeaderCell>
      <ListHeaderCell>Stage</ListHeaderCell>
      <ListHeaderCell class="justify-end">Activity</ListHeaderCell>
    </ListHeader>
    <ListRow v-for="deal in deals" :key="deal.id" :value="deal.id" :route="`/deals/${deal.id}`">
      <ListCell>
        <div class="flex min-w-0 flex-col gap-0.5 py-1">
          <span class="truncate text-base font-medium text-ink-gray-9">{{ nameOf(deal.id).title }}</span>
          <span class="truncate text-sm text-ink-gray-5">
            {{ nameOf(deal.id).from ?? "Unknown sender" }}
          </span>
        </div>
      </ListCell>
      <ListCell><PersonChip :id="deal.creator_id" /></ListCell>
      <ListCell class="justify-end font-medium tabular-nums text-ink-gray-8">{{ value(deal.id) }}</ListCell>
      <ListCell><StateBadge :state="deal.state" /></ListCell>
      <ListCell class="justify-end text-sm text-ink-gray-5">
        {{ deal.stalled_at ? `Stalled ${ago(deal.stalled_at)}` : ago(deal.last_activity) }}
      </ListCell>
    </ListRow>
  </DataTable>
</template>
