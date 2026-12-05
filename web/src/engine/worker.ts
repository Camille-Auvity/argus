/// <reference lib="webworker" />
// In-browser backend (static / GitHub Pages build): runs the FastAPI app with
// Pyodide in a web worker, so heavy pricing never freezes the page.

const PYODIDE_VERSION = "0.26.4";
const PYODIDE_URL = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`;
// packages shipped by Pyodide itself
const PYODIDE_PACKAGES = ["numpy", "scipy", "pandas", "pydantic", "sqlite3", "ssl", "micropip"];
// pure-Python wheels, pinned to versions compatible with Pyodide's typing-extensions / pydantic. The static build copies
// them to engine/wheels/ (scripts/export_static.py reads this same list); PyPI is only the fallback.
import PYPI_PACKAGES from "./pypi-packages.json";
// engine files of the site: past this delay, the boot screen shows an error and a Retry button rather than waiting forever
const FETCH_TIMEOUT_MS = 120_000;

export type WorkerIn =
  | { type: "init"; base: string; positions: string | null }
  | { type: "request"; id: number; method: string; path: string; body: string | null };

export type WorkerOut =
  | { type: "progress"; step: string; done: number; total: number }
  | { type: "ready"; manifest: Record<string, unknown> }
  | { type: "fatal"; message: string }
  | { type: "response"; id: number; status: number; body: string }
  | { type: "positions"; json: string };

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Pyodide = any;

const post = (msg: WorkerOut) => (self as unknown as Worker).postMessage(msg);
let pyodide: Pyodide = null;
let queue: Promise<unknown> = Promise.resolve();

/** fetch that fails loudly: an HTTP error (a 404 page would otherwise reach SQLite as a database) or no answer. */
async function fetchOk(url: string, init: RequestInit = {}, timeoutMs = FETCH_TIMEOUT_MS): Promise<Response> {
  const name = url.replace(/^.*\/engine\//, "engine/").replace(/\?.*$/, "");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const r = await fetch(url, { ...init, signal: controller.signal });
    if (!r.ok) throw new Error(`${name}: HTTP ${r.status}`);
    return r;
  } catch (e) {
    if (controller.signal.aborted) throw new Error(`${name}: no answer after ${timeoutMs / 1000} s`);
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

type Manifest = Record<string, unknown> & { built_at?: string; zip_hash?: string; db_hash?: string; wheels?: string[] };

async function init(base: string, positions: string | null) {
  const total = 5;
  // The engine files download while Python starts. GitHub Pages lets browsers keep them 10 minutes, while the page's
  // own scripts change name at each build: the manifest is always re-read, and the hash of each file versions it, so
  // a deploy that leaves the code unchanged (the hourly data refresh) does not make visitors download it again.
  const manifestP: Promise<Manifest> = fetchOk(`${base}engine/manifest.json`, { cache: "no-store" }, 30_000).then((r) => r.json());
  const filesP = manifestP.then((m) => {
    const fallback = encodeURIComponent(String(m.built_at ?? Date.now()));
    return Promise.all([
      fetchOk(`${base}engine/argus.zip?v=${m.zip_hash ?? fallback}`).then((r) => r.arrayBuffer()),
      fetchOk(`${base}engine/qplat.db?v=${m.db_hash ?? fallback}`).then((r) => r.arrayBuffer()),
    ]);
  });
  // awaited below; until then, no unhandled rejection while Python is still loading
  manifestP.catch(() => undefined);
  filesP.catch(() => undefined);

  post({ type: "progress", step: "Chargement de Python (WebAssembly)", done: 0, total });
  const { loadPyodide } = await import(/* @vite-ignore */ `${PYODIDE_URL}pyodide.mjs`);
  pyodide = await loadPyodide({ indexURL: PYODIDE_URL });

  post({ type: "progress", step: "Bibliothèques scientifiques : numpy, scipy, pandas", done: 1, total });
  await pyodide.loadPackage(PYODIDE_PACKAGES);

  post({ type: "progress", step: "Serveur d'API (FastAPI)", done: 2, total });
  const manifest = await manifestP;
  const micropip = pyodide.pyimport("micropip");
  // wheels served by the site itself when the build could copy them; otherwise the same pinned versions from PyPI
  const wheels = Array.isArray(manifest.wheels) && manifest.wheels.length === PYPI_PACKAGES.length
    ? manifest.wheels.map((f) => new URL(`${base}engine/wheels/${f}`, self.location.origin).href)
    : PYPI_PACKAGES;
  await micropip.install(wheels, { deps: false });

  post({ type: "progress", step: "Moteur de pricing et données de marché", done: 3, total });
  const [code, db] = await filesP;
  pyodide.unpackArchive(code, "zip", { extractDir: "/home/pyodide/argus" });
  pyodide.FS.writeFile("/home/pyodide/qplat.db", new Uint8Array(db));

  post({ type: "progress", step: "Démarrage de l'application", done: 4, total });
  pyodide.globals.set("_positions", positions);
  await pyodide.runPythonAsync(`
import sys
sys.path.insert(0, "/home/pyodide/argus")
from api import browser
browser.setup("/home/pyodide/qplat.db", _positions)
`);
  post({ type: "ready", manifest });
}

async function handle(id: number, method: string, path: string, body: string | null) {
  try {
    pyodide.globals.set("_m", method);
    pyodide.globals.set("_p", path);
    pyodide.globals.set("_b", body);
    const res = await pyodide.runPythonAsync("await browser.handle(_m, _p, _b)");
    const [status, text] = res.toJs();
    res.destroy();
    post({ type: "response", id, status, body: text });
    // the visitor's book lives in their browser: hand it back after every change
    if (method !== "GET" && path.startsWith("/api/portfolio") && status < 400) {
      post({ type: "positions", json: await pyodide.runPythonAsync("browser.export_positions()") });
    }
  } catch (e) {
    post({ type: "response", id, status: 500, body: JSON.stringify({ detail: String((e as Error).message ?? e) }) });
  }
}

self.onmessage = (event: MessageEvent<WorkerIn>) => {
  const msg = event.data;
  if (msg.type === "init") {
    init(msg.base, msg.positions).catch((e) => post({ type: "fatal", message: String((e as Error).message ?? e) }));
  } else if (msg.type === "request") {
    // one Python runtime: requests are served one after the other
    queue = queue.then(() => handle(msg.id, msg.method, msg.path, msg.body));
  }
};
