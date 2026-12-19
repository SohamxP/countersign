import { createRouter, createWebHistory, type RouteRecordRaw } from "vue-router";

export const routes: RouteRecordRaw[] = [
  { path: "/", name: "Dashboard", component: () => import("./pages/DashboardPage.vue") },
  { path: "/inbox", name: "Inbox", component: () => import("./pages/InboxPage.vue") },
  { path: "/deals/:dealId", name: "Deal", component: () => import("./pages/DealPage.vue") },
  { path: "/approvals", name: "Approvals", component: () => import("./pages/ApprovalsPage.vue") },
  { path: "/recovery", name: "Recovery", component: () => import("./pages/RecoveryPage.vue") },
  { path: "/creators", name: "Creators", component: () => import("./pages/CreatorsPage.vue") },
  { path: "/activity", name: "Agent activity", component: () => import("./pages/ActivityPage.vue") },
  { path: "/:pathMatch(.*)*", redirect: "/" },
];

export const router = createRouter({ history: createWebHistory(), routes });
