<script setup lang="ts">
import { Avatar, Badge, Progress } from "frappe-ui";
import type { Match } from "../api/types";
import { money, words } from "../lib/format";
import EmptyState from "./EmptyState.vue";

/** Maximum points per signal, from the backend matching engine. */
const WEIGHTS: Record<string, number> = {
  niche: 30,
  financial: 25,
  audience: 20,
  engagement: 10,
  preferences: 10,
  past_performance: 5,
};
const CHECKS = { pass: "green", conflict: "red", unknown: "gray" } as const;
const FINANCE = { feasible: "green", shortfall: "amber", unknown: "gray", over_limit: "red" } as const;

defineProps<{ matches: Match[]; chosen?: string | null }>();

function financeLabel({ financial }: Match) {
  return financial.creator_net == null
    ? `Finances ${words(financial.status).toLowerCase()}`
    : `Creator nets ${money(financial.creator_net, financial.currency)}`;
}

function share(name: string, points: string) {
  return (Number(points) / (WEIGHTS[name] ?? Math.max(Number(points), 1))) * 100;
}
</script>

<template>
  <EmptyState v-if="!matches.length" title="No eligible creators">
    Conflicts or missing terms ruled everyone out.
  </EmptyState>
  <ol v-else class="flex flex-col divide-y divide-outline-gray-2">
    <li v-for="(match, index) in matches" :key="match.creator_id" class="flex flex-col gap-3 py-4 first:pt-0 last:pb-0">
      <div class="flex items-center gap-2">
        <Avatar :label="words(match.creator_id)" size="lg" />
        <div class="flex min-w-0 flex-1 flex-col">
          <span class="truncate text-base font-medium text-ink-gray-9" :title="match.creator_id">
            {{ words(match.creator_id) }}
          </span>
          <span class="text-sm text-ink-gray-5">Rank {{ index + 1 }}</span>
        </div>
        <Badge v-if="chosen === match.creator_id" label="Selected" theme="green" />
        <span class="text-xl font-semibold tabular-nums text-ink-gray-9">
          {{ Number(match.score) }}<span class="text-sm font-normal text-ink-gray-5"> / 100</span>
        </span>
      </div>
      <ul class="flex flex-col gap-1.5">
        <li v-for="(points, name) in match.components" :key="name" class="flex items-center gap-2 text-sm">
          <span class="w-28 shrink-0 text-ink-gray-6">{{ words(String(name)) }}</span>
          <Progress class="flex-1" :value="share(String(name), points)" size="sm" />
          <span class="w-12 shrink-0 text-right tabular-nums text-ink-gray-6">
            {{ Number(points) }} / {{ WEIGHTS[name] ?? Number(points) }}
          </span>
        </li>
      </ul>
      <div class="flex flex-wrap gap-1.5">
        <Badge :label="financeLabel(match)" :theme="FINANCE[match.financial.status]" />
        <Badge
          v-for="(check, name) in match.checks"
          :key="name"
          :label="`${words(String(name))}: ${check}`"
          :theme="CHECKS[check]"
        />
      </div>
      <p v-if="match.financial.gross_shortfall != null" class="text-sm text-ink-gray-5">
        Needs {{ money(match.financial.required_gross, match.financial.currency) }} gross, a shortfall
        of {{ money(match.financial.gross_shortfall, match.financial.currency) }}.
      </p>
      <p v-if="match.clarification.length" class="text-sm text-ink-gray-5">
        To clarify: {{ match.clarification.map(words).join(", ") }}
      </p>
    </li>
  </ol>
</template>
