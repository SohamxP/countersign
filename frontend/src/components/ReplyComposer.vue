<script setup lang="ts">
import { Button, ErrorMessage, Textarea } from "frappe-ui";
import { computed, ref } from "vue";
import { describeError } from "../api/client";
import { useReply } from "../api/queries";
import type { Party } from "../api/types";
import { REPLY_SCENARIOS, buildReply } from "../lib/scenarios";

/** Stands in for the mailbox: posts the other party's reply to the deal. */
const props = defineProps<{ dealId: string; role: Party }>();
const body = ref("");
const reply = useReply(() => props.dealId);
const scenarios = computed(() => REPLY_SCENARIOS.filter((item) => item.role === props.role));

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
          v-for="scenario in scenarios"
          :key="scenario.key"
          :label="scenario.title"
          variant="outline"
          @click="body = scenario.body"
        />
      </div>
    </div>
    <Textarea
      v-model="body"
      :rows="3"
      :aria-label="`Reply from the ${role}`"
      placeholder="Pick a scripted reply above, or write one."
    />
    <div class="flex flex-wrap items-center justify-between gap-2">
      <p class="text-sm text-ink-gray-5">
        Scripted mode understands the replies above. Other wording needs clarification.
      </p>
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
