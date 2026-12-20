<script setup lang="ts">
import { Avatar } from "frappe-ui";
import type { Message } from "../api/types";
import { dateTime } from "../lib/format";
import EmptyState from "./EmptyState.vue";

const SENDERS = { brand: "Brand", creator: "Creator", manager: "You, via Countersign" };

/** Server order is kept: fixture timestamps are not reliable for sorting. */
defineProps<{ messages: Message[] }>();
</script>

<template>
  <EmptyState v-if="!messages.length" title="No messages yet" />
  <ol v-else class="flex flex-col gap-4">
    <li
      v-for="message in messages"
      :key="message.event_id"
      class="flex max-w-[85%] gap-2.5"
      :class="message.direction === 'outgoing' ? 'flex-row-reverse self-end' : ''"
    >
      <Avatar :label="SENDERS[message.sender_role]" size="lg" />
      <div
        class="flex flex-col gap-1 rounded-5 px-3 py-2"
        :class="message.direction === 'outgoing' ? 'bg-surface-gray-3' : 'bg-surface-gray-1'"
      >
        <p class="flex flex-wrap items-baseline gap-x-2 text-sm">
          <span class="font-medium text-ink-gray-9">{{ SENDERS[message.sender_role] }}</span>
          <span class="text-ink-gray-5">{{ dateTime(message.occurred_at) }}</span>
          <span v-if="message.direction === 'outgoing' && message.simulated" class="text-ink-gray-5">
            Simulated send
          </span>
        </p>
        <p class="text-p-base text-ink-gray-8">{{ message.content }}</p>
      </div>
    </li>
  </ol>
</template>
