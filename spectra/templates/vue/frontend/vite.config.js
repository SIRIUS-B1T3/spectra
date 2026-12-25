import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// base "./": üretimde varlıklar app://localhost/ altında göreli çözülür.
export default defineConfig({ base: "./", plugins: [vue()], build: { outDir: "dist", target: "es2020" }, clearScreen: false });
