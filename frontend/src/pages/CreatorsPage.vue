<script setup lang="ts">
import { Select } from "frappe-ui";
import { ListCell, ListHeader, ListHeaderCell, ListRow } from "frappe-ui/list";
import { computed, ref } from "vue";
import { useCreators, useDeals, useMatches } from "../api/queries";
import type { Candidate } from "../api/types";
import DataTable from "../components/DataTable.vue";
import EmptyState from "../components/EmptyState.vue";
import MatchList from "../components/MatchList.vue";
import PageBody from "../components/PageBody.vue";
import PersonChip from "../components/PersonChip.vue";
import QueryState from "../components/QueryState.vue";
import SectionCard from "../components/SectionCard.vue";
import { date, money, percent, shortId } from "../lib/format";
import { useDealNames } from "../lib/useDealNames";

const COLUMNS = ["minmax(0,1.6fr)", "minmax(0,1fr)", "minmax(0,1fr)", "8rem", "7rem", "8rem", "9rem"];

const creators = useCreators();
const deals = useDeals();
const nameOf = useDealNames();
const picked = ref<string>();

const campaigns = computed(() => deals.data.value ?? []);
const dealId = computed(() => picked.value ?? campaigns.value[0]?.id);
const matches = useMatches(dealId);
const chosen = computed(() => campaigns.value.find((deal) => deal.id === dealId.value)?.creator_id);
const options = computed(() =>
  campaigns.value.map((deal) => ({
    label: `${nameOf(deal.id).title} (${shortId(deal.id)})`,
    value: deal.id,
  })),
);

function rosterSize(count: number) {
  return count === 1 ? "1 creator" : `${count} creators`;
}

function availability(creator: Candidate) {
  if (creator.available === false) return "Unavailable";
  if (creator.available_from) return `From ${date(creator.available_from)}`;
  return creator.available ? "Available" : "Unknown";
}

function exclusivity(days: number | null) {
  if (days == null) return "Unknown";
  return days === 0 ? "Accepts none" : `Up to ${days} days`;
}
</script>

<template>
  <PageBody :crumbs="[{ label: 'Creators' }]">
    <SectionCard title="Roster" :note="creators.data.value ? rosterSize(creators.data.value.length) : null" flush>
      <QueryState :query="{ data: creators.data.value, error: creators.error.value, isPending: creators.isPending.value }">
        <EmptyState v-if="!creators.data.value?.length" title="No creators in this workspace" />
        <DataTable v-else :columns="COLUMNS" min-width="60rem" :row-height="48">
          <ListHeader>
            <ListHeaderCell>Creator</ListHeaderCell>
            <ListHeaderCell>Niche</ListHeaderCell>
            <ListHeaderCell>Platforms</ListHeaderCell>
            <ListHeaderCell class="justify-end">Minimum net</ListHeaderCell>
            <ListHeaderCell class="justify-end">Engagement</ListHeaderCell>
            <ListHeaderCell>Availability</ListHeaderCell>
            <ListHeaderCell>Exclusivity</ListHeaderCell>
          </ListHeader>
          <ListRow v-for="creator in creators.data.value" :key="creator.creator_id" :value="creator.creator_id">
            <ListCell><PersonChip :id="creator.creator_id" /></ListCell>
            <ListCell>{{ creator.niche ?? "Unknown" }}</ListCell>
            <ListCell>{{ creator.platforms?.join(", ") ?? "Unknown" }}</ListCell>
            <ListCell class="justify-end tabular-nums">{{ money(creator.minimum_net, creator.currency) }}</ListCell>
            <ListCell class="justify-end tabular-nums">{{ percent(creator.engagement) }}</ListCell>
            <ListCell>{{ availability(creator) }}</ListCell>
            <ListCell>{{ exclusivity(creator.max_exclusivity_days) }}</ListCell>
          </ListRow>
        </DataTable>
      </QueryState>
    </SectionCard>

    <SectionCard title="Recommendations" note="Top three by score. Conflicts are excluded.">
      <EmptyState v-if="!campaigns.length" title="No campaigns yet">
        Recommendations appear once a brand email is read.
      </EmptyState>
      <template v-else>
        <Select
          class="max-w-sm"
          label="Campaign"
          :model-value="dealId"
          :options="options"
          @update:model-value="picked = String($event)"
        />
        <QueryState :query="{ data: matches.data.value, error: matches.error.value, isPending: matches.isPending.value }">
          <MatchList :matches="matches.data.value ?? []" :chosen="chosen" />
        </QueryState>
      </template>
    </SectionCard>
  </PageBody>
</template>
