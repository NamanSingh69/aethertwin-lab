/// <reference types="vitest/config" />
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
/**
 * web/dist is committed and CI compares it with a fresh build. In a source map an imported picture reads
 * `import.meta.ROLLDOWN_FILE_URL_<id>`, and <id> only counts which asset was loaded first, so it differs from one
 * build to the next. The maps (never the code) get a constant instead.
 */
const stableMaps = (): Plugin => ({
  name: "aethertwin-stable-maps",
  apply: "build",
  generateBundle: {
    order: "post",
    handler(_, bundle) {
      for (const file of Object.values(bundle))
        if (file.type === "asset" && file.fileName.endsWith(".map"))
          file.source = String(file.source).replace(/ROLLDOWN_FILE_URL_[\w-]+/g, "ROLLDOWN_FILE_URL_ASSET");
    },
  },
});
export default defineConfig({
  plugins: [react(), stableMaps()],
  // The studio build is never the static showcase (vite.showcase.config.ts is);
  // a literal lets the minifier drop every showcase branch and its lazy chunk.
  define: { "import.meta.env.VITE_SHOWCASE": JSON.stringify("0") },
  // Playwright owns e2e/; Vitest runs the unit and contract suites only.
  test: { include: ["tests/**/*.test.ts"] },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8080",
      "/ws": { target: "ws://127.0.0.1:8080", ws: true },
    },
  },
  build: {
    target: "es2022",
    sourcemap: true,
    manifest:true,
    chunkSizeWarningLimit: 850,
    rolldownOptions: {
      input: { index: "index.html", benchmark: "benchmark.html", explainer: "explainer.html" },
      output:{codeSplitting:{groups:[
        {name:'spatial-contracts',test:/[\\/]src[\\/](lib[\\/](types|geometry|viewParams)|scene[\\/]assets)\.ts$/,priority:30},
        // Post-processing, shader and decoder modules stay with their lazy importers.
        {name:'three-vendor',test:/[\\/]node_modules[\\/]three[\\/](?!examples[\\/]jsm[\\/](postprocessing|shaders|libs)[\\/])/,priority:20},
        {name:'react-vendor',test:/[\\/]node_modules[\\/](react|react-dom|scheduler)[\\/]/,priority:20},
      ]}},
    },
  },
});
