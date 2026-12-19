<script setup lang="ts">
import { Avatar, Button, ErrorMessage, Textarea, TextInput } from "frappe-ui";
import { computed, reactive } from "vue";
import { useRouter } from "vue-router";
import { describeError } from "../api/client";
import { useDealViews, useInbox, useIngest } from "../api/queries";
import EmptyState from "../components/EmptyState.vue";
import PageBody from "../components/PageBody.vue";
import QueryState from "../components/QueryState.vue";
import SectionCard from "../components/SectionCard.vue";
import StateBadge from "../components/StateBadge.vue";
import { useAiMode } from "../jobs/useAiMode";
import { ago, termsSummary, words } from "../lib/format";
import { EMAIL_SCENARIOS, buildEmail, type EmailScenario } from "../lib/scenarios";

const router = useRouter();
const inbox = useInbox();
const ingest = useIngest();
const messages = computed(() => inbox.data.value ?? []);
const deals = useDealViews(() => [...new Set(messages.value.map((message) => message.deal_id))]);

const mode = useAiMode();
const draft = reactive({ sender: "", subject: "", body: "" });
const complete = computed(() => Boolean(draft.sender.trim() && draft.subject.trim() && draft.body.trim()));

const HINTS = {
  scripted: "Scripted mode understands only the two samples. Other emails need clarification.",
  live: "The live AI reads any email. The samples are examples.",
  unknown: "Use a sample, or write your own email below.",
};

/** Stands in for a mailbox connection during the demo. */
function simulate(email: Pick<EmailScenario, "sender" | "subject" | "body">) {
  ingest.mutate(buildEmail(email), {
    onSuccess: (receipt) => router.push(`/deals/${receipt.deal_id}`),
  });
}
</script>

<template>
  <PageBody :crumbs="[{ label: 'Inbox' }]">
    <SectionCard title="Simulate an incoming brand email" note="Stands in for a connected mailbox">
      <div class="grid gap-3 md:grid-cols-2">
        <button
          v-for="scenario in EMAIL_SCENARIOS"
          :key="scenario.key"
          type="button"
          class="flex flex-col gap-1.5 rounded-5 border border-outline-gray-2 bg-surface-gray-1 p-3 text-left hover:border-outline-gray-4 disabled:opacity-60"
          :disabled="ingest.isPending.value"
          @click="simulate(scenario)"
        >
          <span class="text-base font-medium text-ink-gray-9">{{ scenario.title }}</span>
          <span class="text-p-base text-ink-gray-7">{{ scenario.body }}</span>
          <span class="text-sm text-ink-gray-5">{{ scenario.outcome }}</span>
        </button>
      </div>
      <form class="flex flex-col gap-3 border-t border-outline-gray-2 pt-4" @submit.prevent="simulate(draft)">
        <div class="grid gap-3 md:grid-cols-2">
          <TextInput v-model="draft.sender" label="From" type="email" placeholder="brand@example.test" />
          <TextInput v-model="draft.subject" label="Subject" placeholder="Campaign name" />
        </div>
        <Textarea v-model="draft.body" label="Email" :rows="3" placeholder="Write the brand's brief." />
        <div class="flex flex-wrap items-center justify-between gap-2">
          <p class="text-sm text-ink-gray-5">{{ HINTS[mode] }} No real email is read or sent.</p>
          <Button
            type="submit"
            variant="solid"
            label="Send to inbox"
            :loading="ingest.isPending.value"
            :disabled="!complete"
          />
        </div>
      </form>
      <ErrorMessage :message="describeError(ingest.error.value)" />
    </SectionCard>

    <SectionCard title="Messages" :note="inbox.data.value ? `${messages.length} received` : null" flush>
      <QueryState :query="{ data: inbox.data.value, error: inbox.error.value, isPending: inbox.isPending.value }">
        <EmptyState v-if="!messages.length" title="The inbox is empty">
          Simulate an email above to start a deal.
        </EmptyState>
        <ul v-else class="flex flex-col divide-y divide-outline-gray-2">
          <li v-for="message in messages" :key="message.event_id">
            <RouterLink
              class="grid grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-3 px-4 py-3 hover:bg-surface-gray-1 md:grid-cols-[auto_13rem_minmax(0,1fr)_10rem_6rem]"
              :to="`/deals/${message.deal_id}`"
            >
              <Avatar :label="message.sender ?? words(message.sender_role)" size="lg" />
              <span class="hidden min-w-0 flex-col gap-0.5 md:flex">
                <span class="truncate text-base font-medium text-ink-gray-9">
                  {{ message.sender ?? `${words(message.sender_role)} reply` }}
                </span>
                <span class="text-sm text-ink-gray-5">{{ words(message.sender_role) }}</span>
              </span>
              <span class="flex min-w-0 flex-col gap-0.5">
                <span class="truncate text-base font-medium text-ink-gray-9">
                  {{ message.subject ?? "Reply on an open deal" }}
                </span>
                <span class="truncate text-base text-ink-gray-6">{{ message.content }}</span>
                <span v-if="deals.get(message.deal_id)" class="text-sm text-ink-gray-5">
                  Campaign: {{ termsSummary(deals.get(message.deal_id)!.campaign_terms) }}
                </span>
              </span>
              <span>
                <StateBadge v-if="deals.get(message.deal_id)" :state="deals.get(message.deal_id)!.state" />
              </span>
              <span class="hidden text-right text-sm text-ink-gray-5 md:block">
                {{ ago(message.occurred_at) }}
              </span>
            </RouterLink>
          </li>
        </ul>
      </QueryState>
    </SectionCard>
  </PageBody>
</template>
