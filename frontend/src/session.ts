import { QueryClient } from "@tanstack/vue-query";
import { computed, ref } from "vue";
import { ApiClient, ApiError } from "./api/client";
import { jobStore } from "./jobs/JobStore";

const TOKEN_KEY = "dealpilot.token";

/** Frappe CRM hands over the manager's workspace in the URL fragment. Store it and drop it from the address bar. */
function adoptHandoff() {
  const token = new URLSearchParams(location.hash.slice(1)).get("token");
  if (!token) return;
  sessionStorage.setItem(TOKEN_KEY, token);
  history.replaceState(null, "", location.pathname + location.search);
}
adoptHandoff();

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5_000,
      // Client errors will not fix themselves. Retry only network and server faults.
      retry: (count, error) => count < 2 && !(error instanceof ApiError && error.status < 500),
    },
  },
});

/** Keeps the bearer token for this browser tab only. The demo key is never stored. */
class Session {
  private readonly token = ref(sessionStorage.getItem(TOKEN_KEY));
  private readonly client = computed(() =>
    this.token.value ? new ApiClient(this.token.value, this.signOut) : null,
  );

  get active() {
    return this.client.value !== null;
  }

  get api() {
    if (!this.client.value) throw new Error("No demo session");
    return this.client.value;
  }

  signIn = async (demoKey: string) => {
    const created = await ApiClient.createSession(demoKey);
    sessionStorage.setItem(TOKEN_KEY, created.access_token);
    this.token.value = created.access_token;
  };

  signOut = () => {
    sessionStorage.removeItem(TOKEN_KEY);
    jobStore.clear();
    queryClient.clear();
    this.token.value = null;
  };
}

export const session = new Session();
