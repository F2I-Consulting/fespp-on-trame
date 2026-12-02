import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  base: "./",
  plugins: [vue()],
  build: {
    lib: {
      entry: "./src/main.js",
      name: "fesviz_calculator",
      formats: ["umd"],
      fileName: (format) => `fesviz_calculator.${format}.js`,
    },
    rollupOptions: {
      external: ["vue"],
      output: { globals: { vue: "Vue" } },
    },
    outDir: "../fesviz_calculator/module/serve",
    assetsDir: ".",
  },
});
