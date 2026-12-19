import vue from "@vitejs/plugin-vue";
import frappeui from "frappe-ui/vite";
import { defineConfig, loadEnv } from "vite";

// DEALPILOT_* variables are read here only. They never reach the bundle.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "DEALPILOT_");
  const target = env.DEALPILOT_API_TARGET || "http://127.0.0.1:8000";
  return {
    plugins: [
      // The backend is FastAPI, so the Frappe proxy, boot data and build paths are off.
      frappeui({ frappeProxy: false, jinjaBootData: false, buildConfig: false, codeLanguages: false }),
      vue(),
    ],
    server: { proxy: { "/api": { target, changeOrigin: true } } },
    // frappe-ui ships source files, so the tests must run it through Vite.
    test: { environment: "node", server: { deps: { inline: ["frappe-ui"] } } },
  };
});
