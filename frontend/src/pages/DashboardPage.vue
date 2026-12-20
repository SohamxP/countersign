<script setup lang="ts">
import { Button } from "frappe-ui";
import { computed, ref } from "vue";
import { useDashboard, useDeals, useRecovery } from "../api/queries";
import type { DealState } from "../api/types";
import DealTable from "../components/DealTable.vue";
import EmptyState from "../components/EmptyState.vue";
import PageBody from "../components/PageBody.vue";
import QueryState from "../components/QueryState.vue";
import SectionCard from "../components/SectionCard.vue";
import StateBadge from "../components/StateBadge.vue";
import { ago } from "../lib/format";
import { PIPELINE, STATES } from "../lib/states";
import { useDealNames } from "../lib/useDealNames";

const NEEDS_MANAGER: DealState[] = ["PENDING_APPROVAL", "CLARIFICATION_REQUIRED"];
const BARS = {
  neutral: "bg-surface-gray-7",
  info: "bg-surface-blue-7",
  warn: "bg-surface-amber-7",
  good: "bg-surface-green-7",
  bad: "bg-surface-red-7",
};

const dashboard = useDashboard();
const stalled = useRecovery();
const deals = useDeals();
const nameOf = useDealNames();
const filter = ref<DealState | null>(null);

const stats = computed(() => [
  { label: "Deals", value: dashboard.data.value?.deals, icon: "lucide-briefcase", to: "/" },
  {
    label: "Awaiting approval",
    value: dashboard.data.value?.pending_actions,
    icon: "lucide-circle-check",
    to: "/approvals",
  },
  { label: "Stalled", value: stalled.data.value?.length, icon: "lucide-history", to: "/recovery" },
  { label: "Creators", value: dashboard.data.value?.creators, icon: "lucide-users", to: "/creators" },
]);

const all = computed(() => deals.data.value ?? []);
const stages = computed(() =>
  PIPELINE.map((state) => ({
    state,
    count: all.value.filter((deal) => deal.state === state).length,
  })).filter((stage) => stage.count > 0),
);
const shown = computed(() =>
  filter.value ? all.value.filter((deal) => deal.state === filter.value) : all.value,
);
const waiting = computed(() => all.value.filter((deal) => NEEDS_MANAGER.includes(deal.state)));
</script>

<template>
  <PageBody :crumbs="[{ label: 'Dashboard' }]">
    <template #actions>
      <Button variant="solid" label="New brand email" icon-left="lucide-plus" route="/inbox" />
    </template>

    <div class="grid grid-cols-2 gap-4 lg:grid-cols-4">
      <RouterLink
        v-for="stat in stats"
        :key="stat.label"
        :to="stat.to"
        class="flex items-center gap-3 rounded-5 border border-outline-gray-2 bg-surface-base p-4 hover:border-outline-gray-3"
      >
        <span class="flex size-9 shrink-0 items-center justify-center rounded-3 bg-surface-gray-2 max-sm:hidden">
          <span class="size-4 text-ink-gray-7" :class="stat.icon" />
        </span>
        <span class="flex min-w-0 flex-col">
          <span class="label-mono">{{ stat.label }}</span>
          <span class="title-display text-3xl tabular-nums">{{ stat.value ?? "–" }}</span>
        </span>
      </RouterLink>
    </div>

    <QueryState :query="{ data: deals.data.value, error: deals.error.value, isPending: deals.isPending.value }">
      <SectionCard v-if="!all.length" title="Pipeline">
        <EmptyState title="No deals yet">
          Go to the <RouterLink class="underline" to="/inbox">Inbox</RouterLink> and simulate an
          incoming brand email.
        </EmptyState>
      </SectionCard>
      <template v-else>
        <div class="grid gap-5 lg:grid-cols-5">
          <SectionCard class="lg:col-span-3" title="Pipeline" :note="`${all.length} deals. Select a stage to filter.`">
            <!-- Pulled out by the row padding, so the labels line up with the title. -->
            <div class="-mx-2 flex flex-col gap-0.5">
              <button
                v-for="stage in stages"
                :key="stage.state"
                type="button"
                class="flex items-center gap-3 rounded-2 px-2 py-1.5 text-left text-base hover:bg-surface-gray-2"
                :class="filter === stage.state ? 'bg-surface-gray-2' : ''"
                :aria-pressed="filter === stage.state"
                @click="filter = filter === stage.state ? null : stage.state"
              >
                <span class="w-40 shrink-0 text-ink-gray-8">{{ STATES[stage.state].label }}</span>
                <span class="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-gray-2">
                  <span
                    class="block h-full rounded-full"
                    :class="BARS[STATES[stage.state].tone]"
                    :style="{ width: `${(stage.count / all.length) * 100}%` }"
                  />
                </span>
                <span class="w-6 shrink-0 text-right font-semibold tabular-nums text-ink-gray-9">
                  {{ stage.count }}
                </span>
              </button>
            </div>
          </SectionCard>
          <SectionCard class="lg:col-span-2" title="Needs your attention" :note="waiting.length || null" flush>
            <EmptyState v-if="!waiting.length" title="You are all caught up">
              The agent has nothing waiting on you.
            </EmptyState>
            <ul v-else class="flex flex-col divide-y divide-outline-gray-2">
              <li v-for="deal in waiting" :key="deal.id">
                <RouterLink
                  class="flex items-center gap-3 px-4 py-3 hover:bg-surface-gray-1"
                  :to="`/deals/${deal.id}`"
                >
                  <span class="flex min-w-0 flex-1 flex-col gap-0.5">
                    <span class="truncate text-base font-medium text-ink-gray-9">
                      {{ nameOf(deal.id).title }}
                    </span>
                    <span class="text-sm text-ink-gray-5">Updated {{ ago(deal.last_activity) }}</span>
                  </span>
                  <StateBadge :state="deal.state" />
                </RouterLink>
              </li>
            </ul>
          </SectionCard>
        </div>
        <SectionCard :title="filter ? STATES[filter].label : 'All deals'" note="Most recent activity first" flush>
          <DealTable :deals="shown" />
        </SectionCard>
      </template>
    </QueryState>
  </PageBody>
</template>
