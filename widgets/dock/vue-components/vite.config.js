import { defineConfig } from "vite";

export default defineConfig({
  base: "./",
  build: {
    lib: {
      entry: "./src/main.js",
      name: "fesviz_dock",
      formats: ["umd"],
      fileName: (format) => `fesviz_dock.${format}.js`,
    },
    rollupOptions: {
      external: ["vue"],
      output: { globals: { vue: "Vue" } },
    },
    outDir: "../fesviz_dock/module/serve",
    assetsDir: ".",
  },
});
