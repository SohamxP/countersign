<script setup lang="ts">
import { Button, ErrorMessage } from "frappe-ui";
import { computed } from "vue";
import { useRoute } from "vue-router";
import { describeError } from "../api/client";
import { useDeal, useMatches, useNegotiate, useRecover } from "../api/queries";
import ActionReview from "../components/ActionReview.vue";
import Conversation from "../components/Conversation.vue";
import DealProgress from "../components/DealProgress.vue";
import JobList from "../components/JobList.vue";
import MatchList from "../components/MatchList.vue";
import PageBody from "../components/PageBody.vue";
import QueryState from "../components/QueryState.vue";
import ReplyComposer from "../components/ReplyComposer.vue";
import SectionCard from "../components/SectionCard.vue";
import StateBadge from "../components/StateBadge.vue";
import TermsList from "../components/TermsList.vue";
import { isActive, useJobs } from "../jobs/useJobs";
import { ago, money, shortId, words } from "../lib/format";
import { pendingAction, waitingOn } from "../lib/states";
import { useDealNames } from "../lib/useDealNames";

const route = useRoute();
const dealId = computed(() => String(route.params.dealId));
const deal = useDeal(dealId);
const matches = useMatches(dealId);
const negotiate = useNegotiate();
const recover = useRecover();
const allJobs = useJobs();
const nameOf = useDealNames();

const name = computed(() => nameOf(dealId.value));
const jobs = computed(() => allJobs.value.filter((job) => job.dealId === dealId.value));
const working = computed(() => jobs.value.some(isActive));
const view = computed(() => deal.data.value);
const action = computed(() => view.value && pendingAction(view.value));
const party = computed(() => (view.value ? waitingOn(view.value.state) : null));
</script>

<template>
  <PageBody :crumbs="[{ label: 'Dashboard', route: '/' }, { label: name.title }]">
    <QueryState :query="{ data: view, error: deal.error.value, isPending: deal.isPending.value }">
      <template v-if="view">
        <header class="flex flex-col gap-4 rounded-5 border border-outline-gray-2 bg-surface-base p-4">
          <div class="flex flex-wrap items-center gap-3">
            <h1 class="min-w-0 flex-1 text-2xl font-semibold text-ink-gray-9">{{ name.title }}</h1>
            <span v-if="view.stalled_at" class="text-sm text-ink-gray-5">
              Stalled {{ ago(view.stalled_at) }}
            </span>
            <StateBadge :state="view.state" />
          </div>
          <p class="flex flex-wrap gap-x-4 gap-y-1 text-base text-ink-gray-6">
            <span>{{ name.from ?? "Unknown sender" }}</span>
            <span v-if="view.campaign_terms.budget">
              {{ money(view.campaign_terms.budget, view.campaign_terms.currency) }} gross
            </span>
            <span v-if="view.creator_id">{{ words(view.creator_id) }}</span>
            <span>Deal {{ shortId(view.id) }}, version {{ view.state_version }}</span>
          </p>
          <DealProgress :state="view.state" :has-creator="Boolean(view.creator_id)" />
        </header>

        <div class="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_22rem]">
          <div class="flex min-w-0 flex-col gap-5">
            <ActionReview v-if="action" :key="action.id" :deal="view" :action="action" />
            <SectionCard title="Conversation" :note="working ? 'The agent is working on this deal' : null">
              <Conversation :messages="view.messages" />
              <ReplyComposer v-if="party && !working" :deal-id="view.id" :role="party" />

              <!-- Actions that are not replies: clarification drafts and simulated stalls. -->
              <div
                v-if="!working && view.state === 'CLARIFICATION_REQUIRED'"
                class="flex flex-col items-start gap-2 border-t border-outline-gray-2 pt-4"
              >
                <p class="text-base text-ink-gray-8">The agent could not act on the last message.</p>
                <Button
                  variant="solid"
                  label="Draft a clarification request"
                  :loading="negotiate.isPending.value"
                  @click="negotiate.mutate(view.id)"
                />
                <ErrorMessage :message="describeError(negotiate.error.value)" />
              </div>
              <div
                v-else-if="!working && party && !view.stalled_at"
                class="flex flex-wrap items-center justify-between gap-2 border-t border-outline-gray-2 pt-4"
              >
                <p class="text-sm text-ink-gray-5">
                  No reply coming? Treat the deal as stalled to get a follow-up draft.
                </p>
                <Button
                  label="Simulate a stall"
                  :loading="recover.isPending.value"
                  @click="recover.mutate(view.id)"
                />
                <ErrorMessage :message="describeError(recover.error.value)" />
              </div>
              <p v-else-if="view.state === 'CONFIRMED'" class="border-t border-outline-gray-2 pt-4 text-base text-ink-gray-8">
                Agreement recorded. Nothing further is needed.
              </p>
              <p v-else-if="view.state === 'REJECTED'" class="border-t border-outline-gray-2 pt-4 text-base text-ink-gray-8">
                You rejected the last proposal and the deal is closed. Start again from the
                <RouterLink class="underline" to="/inbox">Inbox</RouterLink>.
              </p>
            </SectionCard>
          </div>

          <aside class="flex min-w-0 flex-col gap-5">
            <SectionCard title="Campaign terms">
              <TermsList :terms="view.campaign_terms" />
            </SectionCard>
            <SectionCard v-if="view.offers.length" title="Offers">
              <ul class="flex flex-col gap-2.5">
                <li v-for="offer in view.offers" :key="offer.version" class="flex items-baseline gap-2 text-base">
                  <span
                    class="flex-1 tabular-nums"
                    :class="
                      offer.status === 'superseded' || offer.status === 'rejected'
                        ? 'text-ink-gray-4 line-through'
                        : 'font-medium text-ink-gray-9'
                    "
                  >
                    {{ money(offer.amount, offer.currency) }}
                  </span>
                  <span class="text-sm text-ink-gray-5">{{ offer.status }}</span>
                  <span class="w-7 text-right text-sm text-ink-gray-5">v{{ offer.version }}</span>
                </li>
              </ul>
            </SectionCard>
            <SectionCard title="Creator matches">
              <QueryState :query="{ data: matches.data.value, error: matches.error.value, isPending: matches.isPending.value }">
                <MatchList :matches="matches.data.value ?? []" :chosen="view.creator_id" />
              </QueryState>
            </SectionCard>
            <SectionCard v-if="jobs.length" title="Agent jobs">
              <JobList :jobs="jobs" :show-deal="false" />
            </SectionCard>
          </aside>
        </div>
      </template>
    </QueryState>
  </PageBody>
</template>
