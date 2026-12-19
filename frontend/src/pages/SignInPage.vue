<script setup lang="ts">
import { Button, ErrorMessage, Password } from "frappe-ui";
import { ref } from "vue";
import { describeError } from "../api/client";
import { session } from "../session";

const SLOW_MS = 4000;
const demoKey = ref("");
const error = ref<unknown>(null);
const busy = ref(false);
const slow = ref(false);

async function start() {
  busy.value = true;
  error.value = null;
  // A sleeping server needs an explanation, not just a spinner.
  const timer = setTimeout(() => (slow.value = true), SLOW_MS);
  try {
    await session.signIn(demoKey.value.trim());
  } catch (failure) {
    error.value = failure;
  } finally {
    clearTimeout(timer);
    busy.value = false;
    slow.value = false;
  }
}
</script>

<template>
  <main class="flex min-h-screen items-center justify-center bg-surface-gray-1 p-6">
    <form
      class="flex w-full max-w-sm flex-col gap-4 rounded-7 border border-outline-gray-2 bg-surface-base p-6 shadow-lg"
      @submit.prevent="start"
    >
      <p class="flex items-center gap-2 text-lg font-semibold text-ink-gray-9">
        <span class="flex size-7 items-center justify-center rounded-3 bg-surface-gray-7 text-ink-white">
          <span class="lucide-send size-4" />
        </span>
        DealPilot
      </p>
      <div class="flex flex-col gap-1">
        <h1 class="text-xl font-semibold text-ink-gray-9">Start a demo session</h1>
        <p class="text-p-base text-ink-gray-6">
          Each session gets its own simulated agency workspace with a brand and a creator.
        </p>
      </div>
      <Password
        v-model="demoKey"
        label="Demo access key"
        description="Sent once to create the session and never stored. Leave empty for a local backend without a key."
      />
      <ErrorMessage :message="describeError(error)" />
      <Button type="submit" variant="solid" size="md" label="Start session" :loading="busy" />
      <p v-if="slow" class="text-sm text-ink-gray-5">
        The server is waking up. This can take half a minute.
      </p>
    </form>
  </main>
</template>
