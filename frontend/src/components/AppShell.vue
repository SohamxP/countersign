<script setup lang="ts">
import {
  Badge,
  DesktopShell,
  Sidebar,
  SidebarCard,
  SidebarCollapseToggle,
  SidebarHeader,
  SidebarItem,
  SidebarLabel,
  useColorScheme,
} from "frappe-ui";
import { computed } from "vue";
import { useRoute } from "vue-router";
import { useDashboard, useRecovery } from "../api/queries";
import { useAiMode } from "../jobs/useAiMode";
import { isActive, useJobs } from "../jobs/useJobs";
import { MODE_LABELS } from "../lib/agent";
import { session } from "../session";

const route = useRoute();
const { toggleColorScheme } = useColorScheme();
const dashboard = useDashboard();
const stalled = useRecovery();
const jobs = useJobs();
const mode = useAiMode();

/** The disclaimer stays in every mode: nothing leaves the demo workspace. */
const NOTICES = {
  scripted: "Scripted replies stand in for the AI. No real messages are sent.",
  live: "A live AI model drafts every message. No real messages are sent.",
  unknown: "Demo data only. No real messages are sent.",
};

const counts = computed(() => ({
  approvals: dashboard.data.value?.pending_actions ?? 0,
  recovery: stalled.data.value?.length ?? 0,
  activity: jobs.value.filter(isActive).length,
}));

const menu = [
  { label: "Switch theme", icon: "lucide-sun-moon", onClick: toggleColorScheme },
  { label: "End session", icon: "lucide-log-out", onClick: session.signOut },
];
</script>

<template>
  <DesktopShell>
    <template #sidebar>
      <Sidebar>
        <SidebarHeader title="DealPilot" subtitle="Demo Manager" :menu-items="menu" />
        <!-- The header brings its own gutter. Everything below shares this one. -->
        <div class="flex flex-1 flex-col gap-0.5 overflow-y-auto px-2 pt-1.5">
          <SidebarItem
            label="Dashboard"
            icon="lucide-layout-dashboard"
            route="/"
            :active="route.path === '/'"
          />
          <SidebarItem label="Inbox" icon="lucide-inbox" route="/inbox" />
          <SidebarItem label="Approvals" icon="lucide-circle-check" route="/approvals">
            <template v-if="counts.approvals" #suffix>
              <Badge :label="counts.approvals" theme="amber" />
            </template>
          </SidebarItem>
          <SidebarItem label="Recovery" icon="lucide-history" route="/recovery">
            <template v-if="counts.recovery" #suffix>
              <Badge :label="counts.recovery" theme="red" />
            </template>
          </SidebarItem>
          <SidebarLabel>Directory</SidebarLabel>
          <SidebarItem label="Creators" icon="lucide-users" route="/creators" />
          <SidebarLabel>Agent</SidebarLabel>
          <SidebarItem label="Agent activity" icon="lucide-activity" route="/activity">
            <template v-if="counts.activity" #suffix>
              <Badge :label="counts.activity" theme="blue" />
            </template>
          </SidebarItem>
        </div>
        <!-- A card cannot fit the icon rail, so it leaves with the labels. -->
        <SidebarCard
          class="mx-2 mt-auto [[data-state=collapsed]_&]:hidden"
          :title="mode === 'unknown' ? 'Simulated workspace' : `Simulated workspace · ${MODE_LABELS[mode]}`"
          :description="NOTICES[mode]"
        />
        <div class="p-2">
          <SidebarCollapseToggle />
        </div>
      </Sidebar>
    </template>
    <RouterView />
  </DesktopShell>
</template>
