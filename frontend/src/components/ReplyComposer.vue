<script setup lang="ts">
import { Button, ErrorMessage, Textarea } from "frappe-ui";
import { computed, ref } from "vue";
import { describeError } from "../api/client";
import { useReply } from "../api/queries";
import type { DealView, Party } from "../api/types";
import { useAiMode } from "../jobs/useAiMode";
import { suggestReplies } from "../lib/replies";
import { buildReply } from "../lib/scenarios";

const SIMULATED = "The reply is simulated. No real message is sent.";
const HINTS = {
  scripted: "Scripted mode understands only the suggested replies. Other wording needs clarification.",
  live: "The live AI reads any wording. The suggestions are examples.",
  unknown: "Pick a suggestion or write your own reply.",
};

/** Stands in for the mailbox: posts the other party's reply to the deal. */
const props = defineProps<{ deal: DealView; role: Party }>();
const body = ref("");
const mode = useAiMode();
const reply = useReply(() => props.deal.id);
const suggestions = computed(() => {
  const all = suggestReplies(props.deal, props.role);
  return mode.value === "scripted" ? all.filter((suggestion) => suggestion.scripted) : all;
});
const hint = computed(() =>
  mode.value === "scripted" && !suggestions.value.length
    ? "Scripted mode has no reply for this point of the deal. Any wording needs clarification."
    : HINTS[mode.value],
);

function send() {
  reply.mutate(buildReply(props.role, body.value), { onSuccess: () => (body.value = "") });
}
</script>

<template>
  <form class="flex flex-col gap-3 border-t border-outline-gray-2 pt-4" @submit.prevent="send">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="text-base font-medium text-ink-gray-9">Simulate the {{ role }}'s reply</h3>
      <div class="flex flex-wrap gap-1.5">
        <Button
          v-for="suggestion in suggestions"
          :key="suggestion.key"
          :label="suggestion.title"
          variant="outline"
          @click="body = suggestion.body"
        />
      </div>
    </div>
    <Textarea
      v-model="body"
      :rows="3"
      :aria-label="`Reply from the ${role}`"
      :placeholder="suggestions.length ? 'Pick a suggested reply above, or write one.' : 'Write the reply.'"
    />
    <div class="flex flex-wrap items-center justify-between gap-2">
      <p class="text-sm text-ink-gray-5">{{ hint }} {{ SIMULATED }}</p>
      <Button
        type="submit"
        variant="solid"
        label="Send reply"
        :loading="reply.isPending.value"
        :disabled="!body.trim()"
      />
    </div>
    <ErrorMessage :message="describeError(reply.error.value)" />
  </form>
</template>
