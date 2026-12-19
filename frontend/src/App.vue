<script setup lang="ts">
import { FrappeUIProvider } from "frappe-ui";
import AppShell from "./components/AppShell.vue";
import SignInPage from "./pages/SignInPage.vue";
import { session } from "./session";
</script>

<template>
  <FrappeUIProvider>
    <AppShell v-if="session.active" />
    <SignInPage v-else />
  </FrappeUIProvider>
</template>
