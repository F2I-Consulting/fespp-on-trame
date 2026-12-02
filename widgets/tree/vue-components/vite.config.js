import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  base: "./",
  plugins: [vue()],
  build: {
    lib: {
      entry: "./src/main.js",
      name: "fesviz_tree",
      formats: ["umd"],
      // Force .js: with "type":"module", vite would emit .umd.cjs, which the
      // `scripts` path of the python module (fesviz_tree/module) misses.
      fileName: (format) => `fesviz_tree.${format}.js`,
    },
    rollupOptions: {
      external: ["vue"],
      output: { globals: { vue: "Vue" } },
    },
    outDir: "../fesviz_tree/module/serve",
    assetsDir: ".",
  },
});
