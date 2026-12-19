<script setup lang="ts">
import { computed } from "vue";
import { useDealViews, useDeals } from "../api/queries";
import ActionReview from "../components/ActionReview.vue";
import EmptyState from "../components/EmptyState.vue";
import PageBody from "../components/PageBody.vue";
import PersonChip from "../components/PersonChip.vue";
import SectionCard from "../components/SectionCard.vue";
import { termsSummary } from "../lib/format";
import { pendingAction } from "../lib/states";
import { useDealNames } from "../lib/useDealNames";

const deals = useDeals();
const nameOf = useDealNames();
const waiting = computed(() =>
  (deals.data.value ?? []).filter((deal) => deal.state === "PENDING_APPROVAL"),
);
// The API has no list of pending actions, so read each deal that needs one.
const views = useDealViews(() => waiting.value.map((deal) => deal.id));
const queue = computed(() =>
  [...views.value.values()].flatMap((deal) => {
    const action = pendingAction(deal);
    return action ? [{ deal, action }] : [];
  }),
);
</script>

<template>
  <PageBody :crumbs="[{ label: 'Approvals' }]">
    <p class="text-p-base text-ink-gray-6">
      The agent drafts. Nothing is sent or agreed until you decide.
    </p>
    <SectionCard v-if="!waiting.length" title="Queue">
      <EmptyState title="Nothing to approve">New drafts from the agent appear here.</EmptyState>
    </SectionCard>
    <ul v-else class="flex flex-col gap-5">
      <li v-for="item in queue" :key="item.action.id" class="flex flex-col gap-2">
        <div class="flex flex-wrap items-center gap-x-4 gap-y-1">
          <RouterLink class="text-base font-semibold text-ink-gray-9 underline" :to="`/deals/${item.deal.id}`">
            {{ nameOf(item.deal.id).title }}
          </RouterLink>
          <span class="text-sm text-ink-gray-5">{{ termsSummary(item.deal.campaign_terms) }}</span>
          <PersonChip :id="item.deal.creator_id" />
        </div>
        <ActionReview :deal="item.deal" :action="item.action" />
      </li>
    </ul>
  </PageBody>
</template>
