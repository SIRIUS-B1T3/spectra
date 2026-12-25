import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// base "./": üretimde varlıklar app://localhost/ altında göreli çözülür.
export default defineConfig({ base: "./", plugins: [react()], build: { outDir: "dist", target: "es2020" }, clearScreen: false });
