import { copyFileSync, mkdirSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

/** Every route of the app, read from the <Route path=...> elements of main.tsx (nested routes included). */
export function appRoutes(source: string): string[] {
  const routes: string[] = [];
  const parents: string[] = [];
  for (const line of source.split("\n")) {
    if (/<\/Route>/.test(line)) parents.pop();
    const m = line.match(/<Route\s+path="([^"]+)"/);
    if (!m || m[1] === "*") continue;
    const path = m[1].startsWith("/") ? m[1] : `${parents[parents.length - 1] ?? ""}/${m[1]}`;
    if (path !== "/") routes.push(path.replace(/^\//, ""));
    if (!/\/>\s*$/.test(line)) parents.push(path);         // an opening <Route ...> holds child routes
  }
  return routes;
}

// GitHub Pages: the app at every route, so that a deep link answers 200 (models/heston.html serves /models/heston),
// and at 404.html for any other path.
const spaFallback = (): Plugin => ({
  name: "spa-routes",
  closeBundle() {
    const dist = resolve(__dirname, "dist");
    const index = resolve(dist, "index.html");
    copyFileSync(index, resolve(dist, "404.html"));
    const routes = appRoutes(readFileSync(resolve(__dirname, "src/main.tsx"), "utf8"));
    for (const route of routes) {
      // route.html serves /route; route/index.html serves /route/ (a trailing slash, as some sites and mail clients
      // add), which would otherwise be answered by 404.html with an HTTP 404. A route that is also a folder
      // (models/ holds models/heston.html) needs both anyway, whichever the host resolves first.
      for (const file of [`${route}.html`, `${route}/index.html`]) {
        const target = resolve(dist, file);
        mkdirSync(dirname(target), { recursive: true });
        copyFileSync(index, target);
      }
    }
  },
});

// Two builds:
// * default: served by FastAPI (python run.py), API on the same origin;
// * static (VITE_STATIC=1, VITE_BASE=/argus/): GitHub Pages, the API runs in the browser (Pyodide).
export default defineConfig({
  base: process.env.VITE_BASE ?? "/",
  plugins: [react(), ...(process.env.VITE_STATIC === "1" ? [spaFallback()] : [])],
  // In dev, the API runs on :8000 (uvicorn) and Vite proxies /api to it.
  // fs.allow: the documentation page imports ../docs/METHODOLOGIE.md
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000" }, fs: { allow: [".."] } },
  worker: { format: "es" },
  build: { outDir: "dist", chunkSizeWarningLimit: 1500 },
});
