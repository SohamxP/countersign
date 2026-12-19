import { useMutation, useQueries, useQuery } from "@tanstack/vue-query";
import { computed, toValue, type MaybeRefOrGetter } from "vue";
import { jobStore } from "../jobs/JobStore";
import { queryClient, session } from "../session";
import type { Decision, DealView, IncomingEmail, IngestAccepted, Reply } from "./types";

/** Every server-state key starts with this, so one call refreshes all screens. */
export const DATA = ["data"] as const;

export function refreshData() {
  return queryClient.invalidateQueries({ queryKey: DATA });
}

export function useDashboard() {
  return useQuery({ queryKey: [...DATA, "dashboard"], queryFn: () => session.api.dashboard() });
}

export function useDeals() {
  return useQuery({ queryKey: [...DATA, "deals"], queryFn: () => session.api.deals() });
}

export function useInbox() {
  return useQuery({ queryKey: [...DATA, "inbox"], queryFn: () => session.api.inbox() });
}

export function useCreators() {
  return useQuery({ queryKey: [...DATA, "creators"], queryFn: () => session.api.creators() });
}

export function useRecovery() {
  return useQuery({ queryKey: [...DATA, "recovery"], queryFn: () => session.api.recovery() });
}

export function useDeal(id: MaybeRefOrGetter<string | undefined>) {
  return useQuery({
    queryKey: computed(() => dealKey(toValue(id) ?? "")),
    queryFn: () => session.api.deal(toValue(id) ?? ""),
    enabled: computed(() => Boolean(toValue(id))),
  });
}

export function useMatches(dealId: MaybeRefOrGetter<string | undefined>) {
  return useQuery({
    queryKey: computed(() => [...DATA, "matches", toValue(dealId)]),
    queryFn: () => session.api.matches(toValue(dealId) ?? ""),
    enabled: computed(() => Boolean(toValue(dealId))),
  });
}

/** Full views for several deals, by id. List endpoints omit terms and actions. */
export function useDealViews(ids: MaybeRefOrGetter<string[]>) {
  const results = useQueries({
    queries: computed(() =>
      toValue(ids).map((id) => ({ queryKey: dealKey(id), queryFn: () => session.api.deal(id) })),
    ),
  });
  return computed(() => {
    const views = new Map<string, DealView>();
    for (const result of results.value) if (result.data) views.set(result.data.id, result.data);
    return views;
  });
}

export function useIngest() {
  return useJobMutation((email: IncomingEmail) => session.api.ingest(email), "Read incoming email");
}

export function useReply(dealId: MaybeRefOrGetter<string>) {
  return useJobMutation(
    (reply: Reply) => session.api.reply(toValue(dealId), reply),
    (reply) => `Interpret ${reply.sender_role} reply`,
  );
}

export function useRecover() {
  return useJobMutation((dealId: string) => session.api.recover(dealId), "Draft recovery follow-up");
}

export function useNegotiate() {
  return useJobMutation((dealId: string) => session.api.negotiate(dealId), "Draft clarification");
}

export interface DecisionRequest {
  actionId: string;
  approve: boolean;
  decision: Decision;
}

export function useDecision() {
  return useMutation({
    mutationFn: ({ actionId, approve, decision }: DecisionRequest) =>
      approve ? session.api.approve(actionId, decision) : session.api.reject(actionId, decision),
    // Also after a 409, so the manager sees the version that replaced theirs.
    onSettled: refreshData,
  });
}

function useJobMutation<T>(
  run: (input: T) => Promise<IngestAccepted>,
  label: string | ((input: T) => string),
) {
  return useMutation({
    mutationFn: run,
    onSuccess: (receipt, input) => {
      jobStore.track(receipt, typeof label === "string" ? label : label(input));
      refreshData();
    },
  });
}

function dealKey(id: string) {
  return [...DATA, "deal", id];
}
