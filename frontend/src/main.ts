import { VueQueryPlugin } from "@tanstack/vue-query";
import { createApp } from "vue";
import App from "./App.vue";
import "./index.css";
import { router } from "./router";
import { queryClient } from "./session";

createApp(App).use(router).use(VueQueryPlugin, { queryClient }).mount("#root");
