import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// Builds the components as a UMD library straight into the Python package's
// serve directory; Vue stays external, since trame provides it at runtime.
export default defineConfig({
  base: "./",
  plugins: [vue()],
  build: {
    lib: {
      entry: "./src/main.js",
      name: "fesviz_assistant",
      formats: ["umd"],
      fileName: (format) => `fesviz_assistant.${format}.js`,
    },
    rollupOptions: {
      external: ["vue"],
      output: { globals: { vue: "Vue" } },
    },
    outDir: "../fesviz_assistant/module/serve",
    assetsDir: ".",
  },
});
