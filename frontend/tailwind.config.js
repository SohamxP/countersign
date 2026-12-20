import preset, { content } from "frappe-ui/tailwind";

export default {
  presets: [preset],
  content: [...content, "./index.html", "./src/**/*.{vue,ts}"],
  theme: {
    extend: {
      fontFamily: {
        // Editorial pair from the OVO Talent site: italic display serif and mono labels.
        display: ["Fraunces", "Georgia", "serif"],
        mono: ["DM Mono", "ui-monospace", "Menlo", "monospace"],
      },
      colors: { accent: "var(--accent)" },
    },
  },
};
