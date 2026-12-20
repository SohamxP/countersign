<script setup lang="ts">
import { Button, ErrorMessage, LoadingText } from "frappe-ui";
import { computed } from "vue";
import { describeError } from "../api/client";
import { useDealViews, useDeals, useRecover, useRecovery } from "../api/queries";
import ActionReview from "../components/ActionReview.vue";
import EmptyState from "../components/EmptyState.vue";
import PageBody from "../components/PageBody.vue";
import PersonChip from "../components/PersonChip.vue";
import SectionCard from "../components/SectionCard.vue";
import StateBadge from "../components/StateBadge.vue";
import { ago } from "../lib/format";
import { pendingAction, waitingOn } from "../lib/states";
import { useDealNames } from "../lib/useDealNames";

const recovery = useRecovery();
const deals = useDeals();
const recover = useRecover();
const nameOf = useDealNames();

const stalled = computed(() => recovery.data.value ?? []);
const views = useDealViews(() => stalled.value.map((deal) => deal.id));
const waiting = computed(() =>
  (deals.data.value ?? []).filter((deal) => waitingOn(deal.state) && !deal.stalled_at),
);

function followUp(dealId: string) {
  const deal = views.value.get(dealId);
  const action = deal && pendingAction(deal);
  return deal && action ? { deal, action } : null;
}
</script>

<template>
  <PageBody :crumbs="[{ label: 'Recovery' }]">
    <p class="text-p-base text-ink-gray-6">
      Deals that went quiet, and the follow-ups the agent drafted to restart them.
    </p>

    <SectionCard v-if="!stalled.length" title="Stalled deals">
      <EmptyState title="No stalled deals">
        Deals idle for 48 hours appear here with a follow-up.
      </EmptyState>
    </SectionCard>
    <ul v-else class="flex flex-col gap-5">
      <li v-for="deal in stalled" :key="deal.id" class="flex flex-col gap-2">
        <div class="flex flex-wrap items-center gap-x-4 gap-y-1">
          <RouterLink class="text-base font-semibold text-ink-gray-9 underline" :to="`/deals/${deal.id}`">
            {{ nameOf(deal.id).title }}
          </RouterLink>
          <span v-if="deal.stalled_at" class="text-sm text-ink-gray-5">
            Stalled {{ ago(deal.stalled_at) }}
          </span>
          <StateBadge :state="deal.state" />
        </div>
        <ActionReview
          v-if="followUp(deal.id)"
          :key="followUp(deal.id)!.action.id"
          :deal="followUp(deal.id)!.deal"
          :action="followUp(deal.id)!.action"
        />
        <LoadingText v-else text="The agent is drafting a follow-up" />
      </li>
    </ul>

    <SectionCard title="Waiting on a reply" note="Deals that could stall next" flush>
      <EmptyState v-if="!waiting.length" title="No deals are waiting on a reply" />
      <ul v-else class="flex flex-col divide-y divide-outline-gray-2">
        <li
          v-for="deal in waiting"
          :key="deal.id"
          class="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-4 px-4 py-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,1.2fr)_11rem_9rem]"
        >
          <span class="flex min-w-0 flex-col gap-0.5">
            <RouterLink class="truncate text-base font-medium text-ink-gray-9" :to="`/deals/${deal.id}`">
              {{ nameOf(deal.id).title }}
            </RouterLink>
            <span class="text-sm text-ink-gray-5">Last activity {{ ago(deal.last_activity) }}</span>
          </span>
          <span class="hidden lg:block"><PersonChip :id="deal.creator_id" /></span>
          <span class="hidden lg:block"><StateBadge :state="deal.state" /></span>
          <span class="flex justify-end">
            <Button
              label="Simulate a stall"
              :disabled="recover.isPending.value"
              @click="recover.mutate(deal.id)"
            />
          </span>
        </li>
      </ul>
      <ErrorMessage class="p-4" :message="describeError(recover.error.value)" />
    </SectionCard>
  </PageBody>
</template>
