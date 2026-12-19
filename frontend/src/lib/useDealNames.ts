import { computed } from "vue";
import { useInbox } from "../api/queries";

export interface DealName {
  title: string;
  from: string | null;
}

const UNNAMED: DealName = { title: "Untitled deal", from: null };

/** Deals have no name of their own, so use the first email's subject and sender. */
export function useDealNames() {
  const { data } = useInbox();
  const names = computed(() => {
    const byDeal = new Map<string, DealName>();
    // Newest first, so the oldest email is written last and wins.
    for (const message of data.value ?? []) {
      if (message.subject) byDeal.set(message.deal_id, { title: message.subject, from: message.sender });
    }
    return byDeal;
  });
  return (dealId: string) => names.value.get(dealId) ?? UNNAMED;
}
