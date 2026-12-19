<script setup lang="ts">
import { Button, ErrorMessage, Textarea, TextInput } from "frappe-ui";
import { computed, ref } from "vue";
import { ApiError, describeError } from "../api/client";
import { useDecision } from "../api/queries";
import type { Action, DealView, Decision } from "../api/types";
import { money, words } from "../lib/format";

/** The manager's decision on one pending action. Nothing is sent without it. */
const props = defineProps<{ deal: DealView; action: Action }>();
const proposal = props.action.proposal;
const draft = ref(proposal.action === "confirm" ? "" : proposal.draft_message);
const notes = ref("");
const decision = useDecision();

const summary = computed(() => {
  if (proposal.action !== "confirm") {
    return {
      banner: "Drafted by the agent. Waiting for your decision.",
      title: `${words(proposal.action)} to the ${proposal.recipient}`,
      amount: proposal.proposed_budget && money(proposal.proposed_budget, proposal.currency),
      reason: proposal.reason,
      approve: "Approve and send",
    };
  }
  const offer = props.deal.offers.find((item) => item.version === proposal.offer_version);
  return {
    banner: "Both sides agreed. Waiting for your confirmation.",
    title: "Confirm the agreement",
    amount: offer && money(offer.amount, offer.currency),
    reason: "Both sides accepted the same terms. Confirming records the agreement and sends nothing.",
    approve: "Confirm agreement",
  };
});

/** The two messages that prove the agreement. */
const evidence = computed(() => {
  if (proposal.action !== "confirm") return [];
  const quote = (eventId: string) =>
    props.deal.messages.find((message) => message.event_id === eventId)?.content ?? "Message not found";
  return [
    ["Brand", quote(proposal.brand_event_id)],
    ["Creator", quote(proposal.creator_event_id)],
  ];
});

const edited = computed(
  () => proposal.action !== "confirm" && draft.value.trim() !== proposal.draft_message,
);
const canApprove = computed(() => proposal.action === "confirm" || Boolean(draft.value.trim()));
const conflict = computed(
  () => decision.error.value instanceof ApiError && decision.error.value.isConflict,
);

function decide(approve: boolean) {
  const body: Decision = { state_version: props.deal.state_version };
  if (notes.value.trim()) body.notes = notes.value.trim();
  if (approve && edited.value) body.edited_draft = draft.value.trim();
  decision.mutate({ actionId: props.action.id, approve, decision: body });
}
</script>

<template>
  <article class="overflow-hidden rounded-5 border border-outline-amber-3 bg-surface-base">
    <p class="bg-surface-amber-2 px-4 py-2 text-sm font-medium text-ink-amber-7">
      {{ summary.banner }}
    </p>
    <div class="flex flex-col gap-4 p-4">
      <header class="flex flex-wrap items-baseline justify-between gap-2">
        <h3 class="text-lg font-semibold text-ink-gray-9">{{ summary.title }}</h3>
        <span v-if="summary.amount" class="text-lg font-semibold tabular-nums text-ink-gray-9">
          {{ summary.amount }} gross
        </span>
      </header>
      <p class="text-p-base text-ink-gray-6">{{ summary.reason }}</p>
      <dl v-if="evidence.length" class="flex flex-col gap-2 rounded-2 bg-surface-gray-1 p-3">
        <div v-for="[party, text] in evidence" :key="party" class="flex gap-3 text-base">
          <dt class="w-16 shrink-0 text-ink-gray-5">{{ party }}</dt>
          <dd class="text-ink-gray-8">{{ text }}</dd>
        </div>
      </dl>
      <Textarea
        v-else
        v-model="draft"
        label="Message draft"
        :rows="4"
        :description="edited ? 'Edits change the wording only. Check them against the terms.' : ''"
      />
      <TextInput v-model="notes" label="Review note (optional)" />
      <ErrorMessage :message="describeError(decision.error.value)" />
      <p v-if="conflict" class="text-sm text-ink-gray-5">
        Nothing was sent. The latest version of the deal is shown.
      </p>
      <div class="flex flex-wrap items-center gap-2">
        <Button
          variant="solid"
          :label="summary.approve"
          :loading="decision.isPending.value"
          :disabled="!canApprove"
          @click="decide(true)"
        />
        <Button label="Reject" theme="red" :disabled="decision.isPending.value" @click="decide(false)" />
        <span class="ml-auto text-sm text-ink-gray-5">Deal version {{ deal.state_version }}</span>
      </div>
    </div>
  </article>
</template>
