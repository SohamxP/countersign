import { QueryClient } from "@tanstack/vue-query";
import { computed, ref } from "vue";
import { ApiClient, ApiError } from "./api/client";
import { jobStore } from "./jobs/JobStore";

const TOKEN_KEY = "dealpilot.token";

/** Frappe CRM hands over the manager's workspace in the URL fragment. Store it and drop it from the address bar. */
function adoptHandoff() {
  const token = new URLSearchParams(location.hash.slice(1)).get("token");
  if (token === null) return;
  history.replaceState(history.state, "", location.pathname + location.search);
  if (!["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000",
        "http://127.0.0.1:8000"].includes(location.origin)) return;
  if (!/^\/deals\/[A-Za-z0-9_-]{1,128}$/.test(location.pathname) ||
      !/^[A-Za-z0-9_-]{43}$/.test(token)) return;
  if (sessionStorage.getItem(TOKEN_KEY) === token) return;
  if (!window.confirm("Only continue if you opened this deal from your trusted local CRM. Use its workspace in this tab?")) return;
  jobStore.clear();
  sessionStorage.setItem(TOKEN_KEY, token);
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
