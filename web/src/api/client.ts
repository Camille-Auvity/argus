// Typed client for the FastAPI backend (/api, proxied by Vite in dev).
// In the static build the same API runs in the browser (see src/engine).

import { engineRequest, STATIC_MODE } from "../engine/bridge";
import { currentLang } from "../lib/i18n";
import type { Provenance } from "../components/ProvenancePanel";

export type Currency = "USD" | "EUR";

export interface RateSpec {
  mode: "curve" | "flat";
  currency: Currency;
  flat_rate: number;
}

export interface MarketParams {
  spot: number;
  vol: number;
  dividend_yield: number;
  rate: RateSpec;
  ticker?: string | null;
}

export interface Greeks {
  price: number;
  delta: number;
  gamma: number;
  vega: number;
  theta: number;
  rho: number;
}

export interface MethodResult {
  method: string;
  greeks: Greeks;
  std_error: number | null;
  elapsed_ms: number;
}

export interface Profile {
  spots: number[];
  series: Record<string, number[]>;
}

export interface TickerSnapshot {
  ticker: string;
  name: string;
  sector: string | null;
  currency: Currency;
  market: "US" | "EU";
  last: number | null;
  last_date: string | null;
  change: number | null;
  change_pct: number | null;
  dividend_yield: number;
  realized_vol_1y: number | null;
  realized_vol_1m: number | null;
  sparkline: number[];
  sentiment: number | null;
}

export interface Status {
  open_markets: string[];
  markets: Record<string, { tz: string; open: string; close: string; currency: Currency }>;
  last_refresh: string | null;
  sentiment_model: string;
  anthropic_configured: boolean;
  static?: boolean;
}

export interface History {
  dates: string[];
  close: number[];
  realized_vol_1m: (number | null)[];
}

export interface VanillaRequest extends MarketParams {
  strike: number;
  expiry: number;
  option_type: "call" | "put";
  exercise: "european" | "american";
  tree_steps: number;
  mc_paths: number;
}

export interface BarrierRequest extends MarketParams {
  strike: number;
  expiry: number;
  barrier: number;
  barrier_type: "down-and-out" | "down-and-in" | "up-and-out" | "up-and-in";
  option_type: "call" | "put";
  rebate: number;
  monitoring_per_year: number | null;
  mc_paths: number;
}

export interface BarrierResponse {
  results: MethodResult[];
  vanilla_price: number;
  profile: Profile;
  provenance?: Provenance | null;
}

export interface DigitalRequest extends MarketParams {
  strike: number;
  expiry: number;
  option_type: "call" | "put";
  kind: "cash-or-nothing" | "asset-or-nothing";
  cash: number;
  mc_paths: number;
}

export interface DigitalResponse {
  results: MethodResult[];
  vanilla_price: number;
  call_spread: { width: number; price: number }[];
  profile: Profile;
  provenance?: Provenance | null;
}

export interface AsianRequest extends MarketParams {
  strike: number;
  expiry: number;
  n_fixings: number;
  option_type: "call" | "put";
  averaging: "arithmetic" | "geometric";
  mc_paths: number;
}

export interface AsianResponse {
  results: MethodResult[];
  vanilla_price: number;
  variance_reduction: number | null;
  cv_beta: number | null;
  convergence: { n_paths: number; plain: number; plain_se: number; cv: number; cv_se: number }[];
  profile: Profile;
  provenance?: Provenance | null;
}

export interface CliquetRequest extends MarketParams {
  maturity: number;
  frequency: 1 | 2 | 4 | 12;
  local_floor: number | null;
  local_cap: number | null;
  global_floor: number | null;
  global_cap: number | null;
  mc_paths: number;
}

export interface CliquetResponse {
  results: MethodResult[];
  reset_times: number[];
  floor_probability: number;
  cap_hit_rate: number | null;
  floor_hit_rate: number | null;
  histogram: { edges: number[]; counts: number[] };
  vol_profile: Profile;
  provenance?: Provenance | null;
}

export interface AutocallRequest extends MarketParams {
  maturity: number;
  frequency: 1 | 2 | 4 | 12;
  coupon_rate: number;
  autocall_barrier: number;
  coupon_barrier: number;
  protection_barrier: number;
  memory: boolean;
  mc_paths: number;
  with_greeks: boolean;
}

export interface AutocallResponse {
  price: number;
  std_error: number;
  expected_life: number;
  loss_probability: number;
  observation_times: number[];
  redemption_probabilities: number[];
  coupon_probabilities: number[];
  greeks: Greeks | null;
  provenance?: Provenance | null;
}

export interface CurveResponse {
  currency: Currency;
  asof: string;
  source: string;
  quote_type: "par" | "zero";
  quotes: { tenor: number; rate: number }[];
  grid: number[];
  curves: Record<string, { zero: number[]; forward: (number | null)[]; discount: number[] }>;
}

export interface CurveHistory {
  dates: string[];
  series: Record<string, (number | null)[]>;
}

export interface BondRequest {
  currency: Currency;
  maturity: number;
  coupon_rate: number;
  frequency: 1 | 2 | 4;
}

export interface BondResponse {
  dirty_price: number;
  clean_price: number;
  accrued: number;
  ytm: number;
  macaulay_duration: number;
  modified_duration: number;
  convexity: number;
  dv01: number;
  cashflows: { time: number; amount: number; discount: number; pv: number }[];
  provenance?: Provenance | null;
}

export interface FuturePrice {
  price: number;
  basis: number | null;
  curve_currency: Currency;
  provenance?: Provenance | null;
}

export interface SmilePoint {
  strike: number;
  moneyness: number;
  iv: number;
  vendor_iv: number | null;
  mid: number;
  option_type: "call" | "put";
}

export interface SmileResponse {
  asof: string;
  spot: number;
  dividend_yield: number;
  expiries: { expiry: string; days: number; T: number; points: SmilePoint[] }[];
  atm_term_structure: { expiry: string; T: number; iv: number }[];
  provenance?: Provenance | null;
}

export interface NewsItem {
  id: string;
  ticker: string;
  published: string | null;
  title: string;
  publisher: string | null;
  url: string | null;
  summary: string | null;
  score: number | null;
  label: string | null;
  rationale: string | null;
}

export interface SentimentSummary {
  by_ticker: { ticker: string; name: string | null; sector: string | null; market: string; sentiment: number;
    n_articles: number; last_article: string }[];
  by_sector: { sector: string; sentiment: number; n_articles: number }[];
  pending: number;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const english = currentLang() === "en";
  if (STATIC_MODE) {
    // static build: the API runs in the browser (Pyodide worker), same routes and payloads; the language rides as a
    // query parameter because the bridge forwards only the path
    const langPath = english ? `${path}${path.includes("?") ? "&" : "?"}_lang=en` : path;
    const { status, body } = await engineRequest(init?.method ?? "GET", langPath, (init?.body as string | undefined) ?? null);
    let parsed: unknown = null;
    try {
      parsed = JSON.parse(body);
    } catch {
      /* non-JSON body */
    }
    if (status >= 400) {
      const detail = (parsed as { detail?: unknown } | null)?.detail;
      throw new ApiError(status, typeof detail === "string" ? detail : JSON.stringify(detail ?? body));
    }
    return parsed as T;
  }
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(english ? { "X-Lang": "en" } : {}), ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

const post = <T>(path: string, body: unknown) => request<T>(path, { method: "POST", body: JSON.stringify(body) });

export const api = {
  status: () => request<Status>("/api/status"),
  tickers: () => request<TickerSnapshot[]>("/api/tickers"),
  history: (ticker: string, days = 500) =>
    request<History>(`/api/tickers/${encodeURIComponent(ticker)}/history?days=${days}`),
  refresh: (ticker: string) => post<Record<string, string>>(`/api/refresh/${encodeURIComponent(ticker)}`, {}),
  vanilla: (req: VanillaRequest) => post<{ results: MethodResult[] }>("/api/price/vanilla", req),
  vanillaProfile: (req: VanillaRequest) => post<Profile>("/api/price/vanilla/profile", req),
  barrier: (req: BarrierRequest) => post<BarrierResponse>("/api/price/barrier", req),
  autocall: (req: AutocallRequest) => post<AutocallResponse>("/api/price/autocall", req),
  digital: (req: DigitalRequest) => post<DigitalResponse>("/api/price/digital", req),
  asian: (req: AsianRequest) => post<AsianResponse>("/api/price/asian", req),
  cliquet: (req: CliquetRequest) => post<CliquetResponse>("/api/price/cliquet", req),
  fairCoupon: (req: AutocallRequest) => post<{ coupon_rate: number | null }>("/api/price/autocall/fair-coupon", req),
  curve: (ccy: Currency) => request<CurveResponse>(`/api/curves/${ccy}`),
  curveHistory: (ccy: Currency) => request<CurveHistory>(`/api/curves/${ccy}/history`),
  bond: (req: BondRequest) => post<BondResponse>("/api/bonds/analytics", req),
  equityFuture: (ticker: string, maturity: number) => post<FuturePrice>("/api/futures/equity", { ticker, maturity }),
  bondFuture: (req: BondRequest & { delivery: number; conversion_factor: number }) =>
    post<FuturePrice>("/api/futures/bond", req),
  smile: (ticker: string) => request<SmileResponse>(`/api/vol/${encodeURIComponent(ticker)}/smile`),
  news: (ticker?: string, limit = 100) =>
    request<NewsItem[]>(`/api/news?limit=${limit}${ticker ? `&ticker=${encodeURIComponent(ticker)}` : ""}`),
  sentimentSummary: () => request<SentimentSummary>("/api/sentiment/summary"),
  scoreSentiment: () => post<{ scored: number }>("/api/sentiment/score", {}),
};

// ----------------------------------------------------------------------------- method explainers

export interface CalcStep {
  label: string;
  formula: string;
  value: number;
  note: string;
}

export interface ExplainBS {
  inputs: { spot: number; strike: number; T: number; rate: number; dividend_yield: number; vol: number; option_type: string };
  steps: CalcStep[];
  price: number;
  prob_itm: number;
  forward: number;
  density: { s: number[]; pdf: number[] };
}

export interface TreeNode {
  i: number;
  j: number;
  t: number;
  spot: number;
  value: number;
  continuation: number;
  exercise_value: number;
  exercised: boolean;
}

export interface Boundary {
  t: number[];
  s: number[];
}

export interface ExplainTree {
  params: { dt: number; u: number; d: number; p: number; step_discount: number; steps: number };
  steps: CalcStep[];
  nodes: TreeNode[];
  price_display: number;
  convergence: { n: number[]; price: number[] };
  reference: number;
  reference_label: string;
  boundary: Boundary | null;
}

export interface ExplainMC {
  steps: CalcStep[];
  price: number;
  std_error: number;
  reference: number;
  antithetic: { with: { price: number; std_error: number }; without: { price: number; std_error: number }; variance_reduction: number | null };
  paths: { t: number[]; s: number[][] };
  terminal_histogram: { edges: number[]; counts: number[] };
  payoff_histogram: { edges: number[]; counts: number[]; otm_fraction: number };
  convergence: { n: number[]; mean: number[]; lo: number[]; hi: number[] };
}

export interface ExplainLSM {
  steps: CalcStep[];
  price: number;
  std_error: number;
  tree_price: number;
  european_price: number;
  boundary: Boundary;
  tree_boundary: Boundary;
  regression: {
    t: number;
    points: { s: number[]; cashflow: number[]; exercised: boolean[] };
    fit: { s: number[]; continuation: number[]; exercise: number[] };
    coefficients: number[];
    n_itm: number;
    n_exercised: number;
  } | null;
  lsm_steps: number;
  snapshot_step: number;
}

export interface ExplainGreeks {
  method: string;
  rows: { greek: string; formula: string; bump: number; bump_label: string; prices: Record<string, number>; value: number }[];
  closed_form: Record<string, number> | null;
}

export interface VanillaProvenance {
  inputs: {
    spot: number; strike: number; T: number; vol: number; dividend_yield: number; option_type: "call" | "put"; exercise: "european" | "american";
    market: { spot?: number; spot_date?: string; vol?: number | null; vol_returns?: number; vol_from?: string | null; dividend_yield?: number; dividend_updated?: string | null };
    rate: { mode: "curve" | "flat"; currency?: Currency; source?: string; asof?: string; quote_type?: string; pillars?: number[]; zero: number; discount: number };
  };
  black_scholes: { steps: CalcStep[]; d1: number; n_d1: number; forward: number; prob_itm: number; price: number; european_only: boolean;
    greeks: { price: number; delta: number; gamma: number; vega: number; theta: number; rho: number } };
  tree: { steps: number; dt: number; u: number; d: number; p: number; p_last: number; step_discount: number; price: number };
  monte_carlo: { paths: number; price: number; std_error: number; antithetic: boolean; seed: number; lsm_steps: number | null; lsm_degree: number | null };
  bumps: { spot_rel: number; vol_abs: number; rate_abs: number; days: number };
  checks: { parity: { call: number; put: number; forward_value: number }; intrinsic: number };
}

export const explainApi = {
  vanillaProvenance: (req: VanillaRequest & { ticker: string }) => post<VanillaProvenance>("/api/explain/vanilla/provenance", req),
  blackScholes: (req: VanillaRequest) => post<ExplainBS>("/api/explain/black-scholes", req),
  tree: (req: VanillaRequest & { display_steps: number }) => post<ExplainTree>("/api/explain/tree", req),
  monteCarlo: (req: VanillaRequest) => post<ExplainMC>("/api/explain/monte-carlo", req),
  lsm: (req: VanillaRequest & { lsm_steps: number; snapshot_step: number | null }) => post<ExplainLSM>("/api/explain/lsm", req),
  greeks: (req: VanillaRequest & { method: "tree" | "mc" }) => post<ExplainGreeks>("/api/explain/greeks", req),
};

// ----------------------------------------------------------------------------- volatility models

export interface HestonResponse {
  asof: string;
  spot: number;
  dividend_yield: number;
  params: { v0: number; kappa: number; theta: number; sigma: number; rho: number };
  derived: { vol_initiale: number; vol_long_terme: number; feller: number; demi_vie_ans: number };
  quality: { rmse_vol: number; max_error_vol: number; n_points: number; n_evaluations: number; elapsed_s: number; success: boolean; at_bounds: string[] };
  curves: {
    expiry: string; T: number; days: number; rmse_vol: number;
    market: { strike: number[]; iv: number[] };
    calibrated_on: { strike: number[]; iv: number[] };
    model: { strike: number[]; iv: (number | null)[] };
  }[];
  provenance?: Provenance | null;
}

export interface SurfaceHistory {
  ticker: string;
  dates: string[];
  spot: (number | null)[];
  atm: Record<"atm_1m" | "atm_3m" | "atm_6m" | "atm_1y", (number | null)[]>;
  skew_3m: (number | null)[];
  rmse: (number | null)[];
  moneyness: number[];
  days: number[];
  grids: (number | null)[][][];   // [date][maturity][moneyness]
}

export interface SurfaceResponse {
  asof: string;
  spot: number;
  slices: {
    T: number; days: number; a: number; b: number; rho: number; m: number; s: number; rmse_vol: number; forward: number;
    market: { k: number[]; iv: number[] };
    fit: { k: number[]; iv: number[]; local: (number | null)[] };
  }[];
  arbitrage: {
    butterfly: { T: number; min_g: number; ok: boolean }[];
    calendar: { T1: number; T2: number; min_gap: number; ok: boolean }[];
  };
  grid: { k: number[]; T: number[]; implied: (number | null)[][]; local: (number | null)[][] };
  provenance?: Provenance | null;
}

export interface ExoticsRequest {
  barrier: { expiry: number; strike_pct: number; barrier_pct: number; barrier_type: BarrierRequest["barrier_type"]; option_type: "call" | "put" };
  autocall: { maturity: number; frequency: 1 | 2 | 4 | 12; coupon_rate: number; autocall_barrier: number; coupon_barrier: number;
    protection_barrier: number; memory: boolean };
  n_paths: number;
}

export interface ExoticsResponse {
  barrier: { atm_vol: number; rows: { model: string; price: number; std_error: number | null; elapsed_ms: number | null }[] };
  autocall: {
    atm_vol: number;
    observation_times: number[];
    rows: { model: string; price: number; std_error: number; loss_probability: number; expected_life: number;
      redemption_probabilities: number[]; elapsed_ms: number }[];
  };
}

export interface PathDependentRequest {
  digital: { expiry: number; strike_pct: number; option_type: "call" | "put" };
  asian: { expiry: number; strike_pct: number; n_fixings: number; option_type: "call" | "put" };
  cliquet: { maturity: number; frequency: 1 | 2 | 4 | 12; local_floor: number | null; local_cap: number | null;
    global_floor: number | null; global_cap: number | null };
  n_paths: number;
}

export interface ModelRow {
  model: string;
  price: number;
  std_error: number | null;
  elapsed_ms: number | null;
}

export interface PathDependentResponse {
  digital: { atm_vol: number; strike_vol: number; rows: ModelRow[] };
  asian: { atm_vol: number; rows: ModelRow[] };
  cliquet: { atm_vol: number; rows: ModelRow[] };
}

export const modelsApi = {
  heston: (ticker: string) => request<HestonResponse>(`/api/models/${encodeURIComponent(ticker)}/heston`),
  surface: (ticker: string) => request<SurfaceResponse>(`/api/models/${encodeURIComponent(ticker)}/surface`),
  surfaceHistory: (ticker: string) => request<SurfaceHistory>(`/api/models/${encodeURIComponent(ticker)}/surface/history`),
  exotics: (ticker: string, req: ExoticsRequest) => post<ExoticsResponse>(`/api/models/${encodeURIComponent(ticker)}/exotics`, req),
  pathDependent: (ticker: string, req: PathDependentRequest) =>
    post<PathDependentResponse>(`/api/models/${encodeURIComponent(ticker)}/path-dependent`, req),
};

// ----------------------------------------------------------------------------- portfolio

export type PositionKind = "equity" | "option" | "barrier" | "digital" | "asian" | "cliquet" | "autocall" | "bond" | "future" | "cds" | "capfloor" | "fra" | "swaption" | "fxoption" | "varswap";

export interface Exposure {
  key: string;
  market_value: number;
  pnl: number;
  delta_cash: number;
  fx_delta_cash: number;
  gamma_cash: number;
  vega: number;
  theta: number;
  rho: number;
  dv01: number;
  cs01: number;
  jtd: number;
  n: number;
}

export interface PositionRow {
  id: number;
  book: string;
  kind: PositionKind;
  ticker: string | null;
  quantity: number;
  params: Record<string, unknown>;
  label: string;
  description: string;
  currency: string;
  unit_price: number | null;
  entry_price: number | null;
  market_value: number | null;
  market_value_base: number | null;
  pnl_base: number | null;
  delta: number | null;
  delta_cash: number | null;
  gamma_cash: number | null;
  vega: number | null;
  theta: number | null;
  rho: number | null;
  dv01: number | null;
  cs01: number | null;
  jtd: number | null;
  error: string | null;
}

export interface PortfolioResponse {
  base_currency: string;
  valuation_date?: string;
  eurusd?: number;
  vol_source?: Record<string, string>;
  positions: PositionRow[];
  totals: Exposure | null;
  by_underlying: Exposure[];
  by_kind: Exposure[];
  by_book: Exposure[];
  provenance?: Provenance | null;
}

export interface RiskResponse {
  base_currency: string;
  history_days: number;
  stress: { base_value: number; spot_shocks: number[]; vol_shocks: number[]; pnl: number[][]; rate_shocks: { shift: number; pnl: number }[];
    fx_shocks: { shift: number; pnl: number }[]; spread_shocks: { shift: number; pnl: number }[];
    failures?: { shock: { spot_shift?: number; vol_shift?: number; rate_shift?: number; fx_shift?: number }; description: string; error: string }[] };
  var: {
    n_scenarios: number;
    tickers?: string[];
    var_95?: number; es_95?: number; var_99?: number; es_99?: number;
    parametric_var_95?: number; parametric_var_99?: number;
    histogram?: { edges: number[]; counts: number[] };
    worst_scenarios?: { index: number; pnl: number; date: string }[];
  };
  pnl_explain: {
    rows: { id: number; description: string; return: number; actual: number; cash?: number; delta: number; gamma: number; theta: number; residual: number }[];
    totals: { actual: number; delta: number; gamma: number; theta: number; residual: number };
  };
  provenance?: Provenance | null;
}

export interface PositionIn {
  kind: PositionKind;
  quantity: number;
  ticker: string | null;
  params: Record<string, unknown>;
  book: string;
  label: string;
}

export const portfolioApi = {
  get: () => request<PortfolioResponse>("/api/portfolio"),
  risk: () => request<RiskResponse>("/api/portfolio/risk"),
  add: (p: PositionIn) => post<{ id: number; entry_price: number }>("/api/portfolio/positions", p),
  remove: (id: number) => request<{ deleted: number }>(`/api/portfolio/positions/${id}`, { method: "DELETE" }),
  clear: () => request<{ deleted: number }>("/api/portfolio", { method: "DELETE" }),
  demo: () => post<{ created: number }>("/api/portfolio/demo", {}),
  updateSpreads: (id: number, spreads_bp: number[]) =>
    request<{ id: number; unit_price: number }>(`/api/portfolio/positions/${id}/spreads`, { method: "PATCH", body: JSON.stringify({ spreads_bp }) }),
};

// ----------------------------------------------------------------------------- credit

export interface CDSRequest {
  tenors: number[];
  spreads_bp: number[];
  recovery: number;
  rate: RateSpec;
  maturity: number;
  coupon_bp: number;
  notional: number;
  side: "buyer" | "seller";
}

export interface CDSResponse {
  risk: { value: number; par_spread: number; upfront: number; rpv01: number; cs01: number; ir01: number; rec01: number;
    jump_to_default: number; carry_1d: number };
  table: { tenor: number; quoted_bp: number; model_bp: number; hazard: number; survival: number; default_probability: number;
    rpv01: number; upfront_100: number; upfront_500: number }[];
  curves: { t: number[]; survival: number[]; default_probability: number[]; hazard: number[] };
  par_curve: { maturity: number; par_bp: number }[];
  pillars: number[];
  hazards: number[];
  provenance?: Provenance | null;
}

export interface MertonInputs {
  ticker: string;
  name: string;
  currency: Currency;
  spot: number;
  shares_outstanding: number;
  equity: number;
  short_term_debt: number;
  long_term_debt: number;
  total_debt: number;
  kmv_default_point: number;
  equity_vol: number;
  equity_vol_source: string;
  financial_currency: string;
  fundamentals_at: string | null;
}

export interface MertonRequest {
  equity: number;
  equity_vol: number;
  debt_face: number;
  horizon: number;
  currency: Currency;
  recovery: number;
  market_spread_bp: number | null;
  ticker?: string | null;
}

export interface MertonResponse {
  rate: number;
  fit: { equity: number; equity_vol: number; debt_face: number; T: number; r: number; assets: number; asset_vol: number;
    d1: number; d2: number; default_probability: number; debt_value: number; spread: number; recovery: number;
    leverage: number; equity_delta: number };
  spread_bp: number;
  spread_change_for_equity_down_1pct_bp: number;
  term_structure: { T: number[]; spread_bp: number[]; default_probability: number[]; distance_to_default: number[] };
  cds: { tenors: number[]; spreads_bp: number[]; recovery: number };
  hazard: { pillars: number[]; hazards: number[] };
  by_vol: { equity_vol: number; spread_bp: number; pd: number; asset_vol: number }[];
  by_equity: { move: number; spread_bp: number; pd: number; distance_to_default: number; equity_vol: number }[];
  implied_equity_vol: number | null;
  survival_floor: { max_pd_gap: number; at: number } | null;
  provenance?: Provenance | null;
}

export interface SwaptionRequest {
  currency: Currency; expiry_months: number; tenor_years: number; frequency: number; kind: "payer" | "receiver"; settlement: "swap" | "cash";
  strike: number | null; model: "black" | "bachelier" | "sabr"; vol: number; notional: number; market_price: number | null;
  sabr_beta?: number; sabr_rho?: number; sabr_nu?: number;
}

export interface SwaptionResponse {
  expiry: string; start: string; swap_rate: number; strike: number; annuity: number; cash_annuity: number; price_bp: number;
  greeks: { price: number; dv01: number; gamma_1bp: number; vega: number; theta: number; hedge_ratio: number };
  settlement: { swap: number; cash_market: number; cash_tsr: number };
  other_vol: number | null; rule_normal: number | null; atm_normal: number | null; implied_vol: number | null; forward_swap_value: number;
  profile: { strike: number[]; payer: number[]; receiver: number[] };
  smile: { strike: number; black: number | null; normal: number | null }[];
  provenance?: Provenance | null;
  sabr?: { alpha: number; atm_black: number; vol_at_strike: number } | null;
}

export interface ConsistencyRequest { currency: Currency; expiry_months: number; tenor_years: number; vol: number; beta: number }
export interface ConsistencyResponse {
  swap_rate: number; cap_vol: number; rebonato: number; atm_vol: number | null; n_paths: number; log_skew: number; price_gap_bp: number; end_correlation: number;
  rows: { moneyness: number; strike: number; price_bp: number; se_bp: number; vol: number | null; lo: number | null; hi: number | null }[];
  by_beta: { beta: number[]; vol: number[] };
}

export interface SabrLabRequest { forward: number; expiry: number; atm_vol_normal: number; beta: number; rho: number; nu: number; shift: number; mc_paths: number }
export interface SabrLabResponse {
  alpha: number; atm_black: number; strikes: number[]; black: number[]; normal: (number | null)[];
  effects: Record<"rho" | "nu" | "beta", { value: number; normal: (number | null)[] }[]>;
  backbone: { moves: number[]; series: { beta: number; atm_normal: (number | null)[] }[] };
  density: { strike: number[]; pdf: number[]; min: number };
  mc: { strike: number; mc_normal: number | null; hagan_normal: number | null }[]; absorbed: number;
  provenance?: Provenance | null;
}
export interface SabrEquityResponse {
  ticker: string; asof: string; expiry: string; T: number; forward: number; spot: number; beta: number;
  expiries: { expiry: string; days: number }[];
  params: { alpha: number; beta: number; rho: number; nu: number };
  fit: { rmse_vol: number; max_error_vol: number; n_points: number };
  market: { strike: number[]; vol: number[]; model: number[] };
  curve: { strike: number[]; sabr: number[]; svi: number[]; density: number[] };
  provenance?: Provenance | null;
}

export interface ZabrRequest { forward: number; expiry: number; atm_vol_normal: number; beta: number; rho: number; nu: number; gamma: number; shift: number }
export interface ZabrResponse {
  alpha_expansion: number; alpha_pde: number; strikes: number[]; expansion: number[]; pde: number[]; hagan: (number | null)[] | null;
  local_vol: number[]; gammas: { value: number; normal: number[] }[]; absorbed: number; upper_mass: number;
  density: { strike: number[]; pde: number[]; hagan: number[] | null; min_pde: number; min_hagan: number | null };
  provenance?: Provenance | null;
}

export const sabrApi = {
  lab: (req: SabrLabRequest) => post<SabrLabResponse>("/api/sabr/lab", req),
  zabr: (req: ZabrRequest) => post<ZabrResponse>("/api/sabr/zabr", req),
  equity: (ticker: string, expiry: string | null, beta: number) =>
    request<SabrEquityResponse>(`/api/sabr/equity/${encodeURIComponent(ticker)}?beta=${beta}${expiry ? `&expiry=${encodeURIComponent(expiry)}` : ""}`),
};

export interface CmsRequest {
  currency: "USD" | "EUR"; fixing_months: number; tenor_years: number; frequency: 1 | 2; accrual: 0.25 | 0.5 | 1;
  strike: number | null; notional: number; model: "normal" | "black" | "sabr"; vol: number; sabr_beta: number; sabr_rho: number; sabr_nu: number;
}
export interface CmsResponse {
  fixing: string; T: number; pay_time: number; swap_rate: number; cms_rate: number; adjustment: number; annuity: number; p_pay: number;
  a: number; b: number; variance: number; strike: number; leg_value: number; leg_value_naive: number; caplet: number; floorlet: number;
  parity_rhs: number; by_model: Partial<Record<"normal" | "black" | "sabr", number>>; atm_normal: number;
  tail: { strike: number[]; adjustment: number[]; option: number[]; k_all: number[] };
  term: { fixing: number[]; adjustment: number[] };
  lia: { forward: number; in_arrears: number; adjustment: number; value: number; value_natural: number; black_vol: number | null; black_closed_form: number | null; variance: number } | null;
  provenance?: Provenance | null;
}
export interface CmsSpreadRequest {
  currency: "USD" | "EUR"; fixing_months: number; tenor_long: number; tenor_short: number; accrual: 0.25 | 0.5 | 1;
  vol_long: number; vol_short: number; correlation: number; strike: number; option_type: "call" | "put"; notional: number; mc_paths: number;
}
type CmsLeg = { tenor: number; vol: number; forward: number; cms: number; adjustment: number };
export interface CmsSpreadResponse {
  fixing: string; T: number; p_pay: number; legs: { long: CmsLeg; short: CmsLeg }; spread_forward: number; spread_forward_naive: number;
  spread_vol: number; price: number; price_bp: number; twin: number; naive: number; parity_rhs: number;
  mc: { price: number; se: number; paths: number };
  by_rho: { rho: number[]; price_bp: number[]; vol: number[] };
  by_strike: { strike: number[] } & Record<string, number[]>;
  provenance?: Provenance | null;
}

export const cmsApi = {
  price: (req: CmsRequest) => post<CmsResponse>("/api/cms/price", req),
  spread: (req: CmsSpreadRequest) => post<CmsSpreadResponse>("/api/cms/spread", req),
};

export interface HWRequest {
  currency: "USD" | "EUR"; final_years: number; first_exercise_years: number; kind: "payer" | "receiver"; strike: number | null;
  notional: number; calibrate: "sigma" | "both" | "none"; a: number; sigma: number; vol: number; steps_per_year: number;
}
export interface HWResponse {
  a: number; sigma: number; rmse_bp: number | null; strike: number; bermudan: number; max_european: number; best_expiry: number; switch_premium: number;
  strip: { expiry: number; tenor: number; forward: number; market_vol: number; market: number; model: number; model_vol: number | null; tree: number }[];
  boundary: { expiry: number[]; rate: (number | null)[] };
  caps: { expiry: number[]; normal_vol: number[] };
  by_a: { a: number[]; bermudan: number[]; max_european: number[] };
  tree: { steps: number; dt: number; jmax: number; dx: number; curve_error: number };
  provenance?: Provenance | null;
}
export interface CallableRequest {
  currency: "USD" | "EUR"; maturity_years: number; coupon: number; frequency: 1 | 2; kind: "callable" | "puttable"; first_exercise_years: number;
  schedule: "coupon" | "annual" | "once"; strike: number; calibrate: "sigma" | "none"; vol: number; a: number; sigma: number; market_price: number | null; steps_per_year: number;
}
export interface CallableResponse {
  a: number; sigma: number; rmse_bp: number | null; strip: { expiry: number; tenor: number; market: number; model: number }[]; oas: number | null;
  price: number; straight: number; straight_tree: number; option: number; dates: number[]; boundary: { time: number; rate: number | null }[];
  effective: { duration: number; convexity: number }; effective_straight: { duration: number; convexity: number };
  profile: { shift_bp: number[]; bond: number[]; straight: number[] }; by_sigma: { sigma: number[]; price: number[] };
  ytm: number; yields: { date: number; yield: number }[]; worst: number; european: { date: number; tree: number; closed: number };
  tree: { steps: number; dt: number }; provenance?: Provenance | null;
}
export const hullWhiteApi = {
  price: (req: HWRequest) => post<HWResponse>("/api/hull-white/price", req),
  callable: (req: CallableRequest) => post<CallableResponse>("/api/hull-white/callable", req),
};

export const swaptionApi = {
  price: (req: SwaptionRequest) => post<SwaptionResponse>("/api/swaptions/price", req),
  consistency: (req: ConsistencyRequest) => post<ConsistencyResponse>("/api/swaptions/consistency", req),
};

export interface DateInfo { date: string; unadjusted: string; reason: string | null }

export interface FRARequest { currency: Currency; start_months: number; end_months: number; strike: number | null; notional: number; side: "payer" | "receiver" }

export interface FRAResponse {
  calendar: string; trade: DateInfo; spot: string; fixing: string; deposit_end: string; start: DateInfo; end: DateInfo;
  days: number; tau: number; forward: number; strike: number; naive_forward: number; value: number; dv01: number; forward01: number; theta: number;
  replication: { p1: number; p2: number; n1: number; n2: number };
  settlement: { fixing: number[]; paid: number[]; undiscounted: number[] };
  ladder: { shift_bp: number; value: number }[];
  strip: { label: string; start_months: number; end_months: number; start: string; end: string; days: number; forward: number }[];
  provenance?: Provenance | null;
}

export interface CalendarsResponse {
  year: number;
  calendars: { name: string; scope: string; kind: "payment" | "exchange"; business_days: number; holidays: { date: string; key: string }[] }[];
}

export type RollRule = "unadjusted" | "following" | "modified_following" | "modified_following_bimonthly" | "preceding";
export type StubKind = "short_start" | "long_start" | "short_end" | "long_end";
export interface ScheduleRequest {
  currency: Currency; trade: string; years: number; extra_months: number; frequency: number; roll: RollRule; stub: StubKind;
  end_of_month: boolean; rate: number; notional: number;
}
export type Taus = "act360" | "act365" | "thirty360" | "thirtye360" | "thirtye360isda" | "actact" | "icma" | "bus252";
export interface ScheduleResponse {
  calendar: string; trade: string; effective: string; maturity: string; moved: number; stubs: number; interest: Record<Taus, number>;
  rows: ({ start: string; weekday: number; days: number; fixing: string; stub: StubKind | "none" } & DateInfo & Record<`tau_${Taus}`, number>)[];
}
export interface DayCountRequest {
  start: string; end: string; frequency: number; stub: StubKind | "none"; calendar: string; is_maturity: boolean;
}
export interface DayCountResponse {
  days: number; business_days: number; leap_day: boolean;
  rows: { convention: string; value: number | null }[];
  examples: { id: string; convention: string; start: string; end: string; expected: number; value: number }[];
  rolls: { id: string; start: string; expected: string; value: string }[];
}

export const ratesDeskApi = {
  fra: (req: FRARequest) => post<FRAResponse>("/api/rates/fra", req),
  calendars: (year: number) => request<CalendarsResponse>(`/api/rates/calendars?year=${year}`),
  schedule: (req: ScheduleRequest) => post<ScheduleResponse>("/api/rates/schedule", req),
  daycount: (req: DayCountRequest) => post<DayCountResponse>("/api/rates/daycount", req),
};

export interface UnwindRequest {
  tenors: number[]; recovery: number; rate: RateSpec; entry_spreads_bp: number[]; spreads_bp: number[];
  maturity: number; elapsed: number; coupon_bp: number | null; notional: number; side: "buyer" | "seller";
}

export interface UnwindResponse {
  remaining: number; coupon_bp: number; par_entry_bp: number; par_now_bp: number; rpv01: number;
  clean: number; accrued: number; dirty: number; entry_value: number; carry: number; rolldown: number;
  spread_pnl: number; spread_linear: number; spread_convexity: number; total: number; cs01: number;
  jump_to_default: number; survival_to_maturity: number;
  ladder: { shift_bp: number; exact: number; linear: number }[];
  offset: { tau: number[]; pv: number[] };
  provenance?: Provenance | null;
}

export interface UnwindPosition {
  id: number; label: string; currency: Currency; side: "buyer" | "seller"; notional: number; coupon_bp: number;
  maturity: string; held_days: number; error: string | null; par_bp?: number; rpv01?: number; clean?: number;
  accrued?: number; dirty?: number; price_pnl?: number | null; carry?: number; total?: number | null;
}

export interface BasisRequest {
  tenors: number[]; recovery: number; rate: RateSpec; spreads_bp: number[]; maturity: number; coupon_rate: number;
  frequency: number; clean_price: number | null; funding_bp: number; hedge: "face" | "neutral";
}

export interface BasisResponse {
  cds_bp: number; z_bp: number; asw_bp: number; pecs_bp: number | null;
  basis_z_bp: number; basis_asw_bp: number; basis_pecs_bp: number | null;
  clean: number; accrued: number; dirty: number; model_clean: number; riskless_clean: number;
  package: { hedge: number; neutral_hedge: number; default_now: number; survival: number; expected: number; tau: number[]; npv: number[] };
  sweep: { clean: number; z: number; asw: number; pecs: number | null }[];
  provenance?: Provenance | null;
}

export const creditApi = {
  unwind: (req: UnwindRequest) => post<UnwindResponse>("/api/credit/unwind", req),
  unwindPositions: () => request<{ positions: UnwindPosition[] }>("/api/credit/unwind/positions"),
  basis: (req: BasisRequest) => post<BasisResponse>("/api/credit/basis", req),
  cds: (req: CDSRequest) => post<CDSResponse>("/api/credit/cds", req),
  mertonInputs: (ticker: string) => request<MertonInputs>(`/api/credit/merton/${encodeURIComponent(ticker)}/inputs`),
  merton: (req: MertonRequest) => post<MertonResponse>("/api/credit/merton", req),
};

// ----------------------------------------------------------------------------- caps, floors and FX options

export interface CapRequest {
  currency: Currency;
  maturity: number;
  frequency: 1 | 2 | 4 | 12;
  strike: number | null;
  kind: "cap" | "floor";
  model: "black" | "bachelier";
  vol: number;
  notional: number;
  market_price: number | null;
}

export interface CapResponse {
  strike: number;
  atm_strike: number;
  annuity: number;
  price: number;
  price_pct: number;
  running_bp: number;
  greeks: { price: number; dv01: number; gamma_1bp: number; vega: number; theta: number };
  parity: { other_kind: "cap" | "floor"; other_price: number; swap_value: number };
  implied_vol: number | null;
  caplets: { start: number; end: number; accrual: number; forward: number; discount: number; price: number; delta: number; vega: number }[];
  profile: { strike: number[]; cap: number[]; floor: number[] };
  provenance?: Provenance | null;
}

export interface FXMarketResponse {
  pair: string;
  spot: number;
  asof: string;
  realized_vol: Record<string, number | null>;
  tenors: { tenor: string; T: number; rd: number; rf: number; forward: number; points: number }[];
  history: number[];
}

export interface FXRequest {
  expiry: number;
  atm: number;
  rr25: number;
  bf25: number;
  convention: "spot" | "forward" | null;
  option_type: "call" | "put";
  strike_mode: "strike" | "delta" | "atm";
  strike: number | null;
  delta: number;
  notional: number;
  spot: number | null;
}

export interface FXResponse {
  market: { spot: number; forward: number; rd: number; rf: number; T: number; convention: "spot" | "forward" };
  smile: {
    atm: number; rr25: number; bf25_market: number; bf25_smile: number;
    pillars: Record<string, { strike: number; vol: number; delta: number }>;
    market_strangle: { vol: number; call_strike: number; put_strike: number; value: number };
    curve: { strike: number[]; vol: (number | null)[]; vol_first_order: number[]; call_delta: (number | null)[]; density: number[] };
  };
  option: {
    strike: number; vol: number; atm_vol: number; option_type: "call" | "put"; delta: number; smile_effect_usd: number;
    greeks: Record<string, number>;
  };
  provenance?: Provenance | null;
}

export const ratesFxApi = {
  cap: (req: CapRequest) => post<CapResponse>("/api/caps/price", req),
  fxMarket: () => request<FXMarketResponse>("/api/fx/market"),
  fx: (req: FXRequest) => post<FXResponse>("/api/fx/price", req),
};

// ----------------------------------------------------------------------------- variance swaps

export interface VarianceTermResponse {
  asof: string;
  spot: number;
  rows: { T: number; days: number; fair_vol: number; fair_variance: number; atm_vol: number; skew_premium: number;
    put_share: number; heston_vol: number }[];
}

export interface VarianceSwapRequest {
  maturity_days: number;
  vega_notional: number;
  strike_vol: number | null;
  elapsed_days: number;
  n_paths: number;
}

export interface VarianceModelRow {
  model: string;
  fair_vol: number;
  vol_swap: number | null;
  convexity: number | null;
  std_realized_vol: number | null;
  note: string;
}

export interface VarianceSwapResponse {
  asof: string;
  spot: number;
  T: number;
  T_total: number;
  atm_vol: number;
  fair_vol: number;
  fair_variance: number;
  put_share: number;
  replication: { k: number[]; density: number[]; F: number };
  listed: { expiry: string; days: number; listed_vol: number; surface_vol: number; n_strikes: number; strikes: number[];
    contributions: number[]; forward: number } | null;
  models: VarianceModelRow[];
  heston: { v0: number; kappa: number; theta: number; sigma: number; rho: number; convexity_approx_vol: number };
  realized_vol_distribution: { heston: number[]; edges: number[] };
  contract: { strike_vol: number; realized_vol_so_far: number; elapsed_days: number; variance_notional: number; value: number;
    vega: number; expected_variance_pts: number;
    profile: { realized_vol: number[]; variance_swap: number[]; volatility_swap: number[] } };
  provenance?: Provenance | null;
}

export interface VrpResponse {
  series: { date: string[]; vix: number[]; realized_past: (number | null)[] };
  aligned: { date: string[]; implied: number[]; realized_next: number[]; premium_pts2: number[] };
  monthly: { date: string; strike: number; realized: number; pnl: number }[];
  summary: { n_days: number; mean_implied: number; mean_realized: number; share_implied_above: number;
    mean_premium_vol_pts: number; monthly_hit_rate: number | null; monthly_mean_pnl: number | null; monthly_worst_pnl: number | null };
}

export interface VixCheckResponse {
  rows: { date: string; argus: number; vix: number | null; near_days: number; next_days: number; strikes: number }[];
  summary: { n: number; mean_abs_gap: number | null; median_abs_gap: number | null };
}

export const varianceApi = {
  term: (ticker: string) => request<VarianceTermResponse>(`/api/variance/${encodeURIComponent(ticker)}/term`),
  swap: (ticker: string, req: VarianceSwapRequest) => post<VarianceSwapResponse>(`/api/variance/${encodeURIComponent(ticker)}/swap`, req),
  vrp: () => request<VrpResponse>("/api/variance/vrp"),
  vixCheck: () => request<VixCheckResponse>("/api/variance/vix-check"),
};

// ----------------------------------------------------------------------------- allocation

export interface AllocationUniverse {
  base_currency: string;
  risk_free: number;
  assets: { ticker: string; name: string; currency: string; days: number }[];
}

export interface OptimizeRequest {
  tickers: string[];
  lookback_days: number;
  mean_method: "sample" | "shrunk" | "zero";
  cov_method: "sample" | "ledoit-wolf";
  objective: "mean-variance" | "min-variance" | "max-sharpe";
  gamma: number;
  long_only: boolean;
  short_max: number;
  w_max: number;
  l1: number;
  l2: number;
  cost: number;
  holding_days: number;
}

export interface AllocPortfolio {
  weights: Record<string, number>;
  risk_contributions: Record<string, number>;
  expected_return: number;
  volatility: number;
  sharpe: number;
  effective_n: number;
  gross_exposure: number;
  n_active: number;
  turnover: number;
  success: boolean;
}

export interface OptimizeResponse {
  base_currency: string;
  risk_free: number;
  n_obs: number;
  start: string;
  end: string;
  estimates: { tickers: string[]; mu: number[]; vol: number[]; corr: number[][]; cov_shrinkage: number; mean_shrinkage: number; sample_mu: number[] };
  optimal: AllocPortfolio;
  min_variance: AllocPortfolio;
  tangency: AllocPortfolio;
  equal_weight: AllocPortfolio;
  frontier: Record<"long_only" | "with_shorts" | "unconstrained", { ret: number; vol: number }[]>;
  lasso_path: { lambda: number; n_active: number; gross_exposure: number; in_sample_vol: number; out_of_sample_vol: number; weights: Record<string, number> }[];
}

export interface BacktestRequest {
  tickers: string[];
  window: number;
  rebalance_days: number;
  cost: number;
  gamma: number;
  short_max: number;
  w_max: number;
  l1: number;
}

export interface BacktestResponse {
  base_currency: string;
  risk_free: number;
  tickers: string[];
  dates: string[];
  strategies: { name: string; description: string; turnover: number; total_cost: number; wealth: number[]; n_rebalances: number;
    last_weights: Record<string, number>;
    stats: { annual_return: number; volatility: number; sharpe: number; max_drawdown: number; final_wealth: number } }[];
}

export const allocationApi = {
  universe: () => request<AllocationUniverse>("/api/allocation/universe"),
  optimize: (req: OptimizeRequest) => post<OptimizeResponse>("/api/allocation/optimize", req),
  backtest: (req: BacktestRequest) => post<BacktestResponse>("/api/allocation/backtest", req),
};

// ----------------------------------------------------------------------------- research

export type FactorKey = "mkt_rf" | "smb" | "hml" | "mom" | "rmw" | "cma";

export interface VolManagedStats {
  months: number; start: string; end: string; c: number; alpha: number; alpha_t: number; beta: number; r2: number;
  appraisal: number; sharpe_original: number; sharpe_managed: number; mean_original: number; mean_managed: number;
  vol_original: number; vol_managed: number; mdd_original: number; mdd_managed: number; weight_median: number;
  weight_p90: number; weight_max: number; weight_min: number; turnover: number; alpha_ff3: { alpha: number; t: number } | null;
}

export interface VolManagedSummary {
  data_end: string;
  rows: ({ factor: FactorKey; label: string } & Pick<VolManagedStats, "start" | "end" | "months" | "alpha" | "alpha_t" | "beta" | "r2" |
    "appraisal" | "sharpe_original" | "sharpe_managed" | "weight_max" | "alpha_ff3">)[];
}

export interface VolManagedRequest {
  factor: FactorKey;
  mode: "full" | "realtime";
  leverage_cap: number | null;
  cost_bp: number;
  start: string | null;
  end: string | null;
}

export interface VolManagedDetail {
  factor: FactorKey;
  label: string;
  stats: VolManagedStats;
  series: { dates: string[]; log_wealth_original: number[]; log_wealth_managed: number[]; weight: number[]; lagged_vol: number[] };
  buckets: { bucket: number; mean: number; vol: number; mean_over_var: number; lagged_vol: number; months: number }[];
  subperiods: { period: string; alpha: number; alpha_t: number; sharpe_original: number; sharpe_managed: number }[];
  episodes: { episode: string; start: string; end: string; original: number; managed: number }[];
}

export const researchApi = {
  volManagedSummary: (p: Omit<VolManagedRequest, "factor">) => {
    const q = new URLSearchParams({ mode: p.mode, cost_bp: String(p.cost_bp) });
    if (p.leverage_cap != null) q.set("leverage_cap", String(p.leverage_cap));
    if (p.start) q.set("start", p.start);
    if (p.end) q.set("end", p.end);
    return request<VolManagedSummary>(`/api/research/vol-managed/summary?${q}`);
  },
  volManaged: (req: VolManagedRequest) => post<VolManagedDetail>("/api/research/vol-managed", req),
};

// ----------------------------------------------------------------------------- applied theory labs

export interface TreeRequest {
  S0: number; u: number; d: number; R: number; K: number; option_type: "call" | "put"; steps: number; american: boolean;
  ask: number; path: string | null;
}

export interface TreeNodeOut {
  step: number; ups: number; spot: number; value: number; payoff: number; delta: number | null; bond: number | null;
  pi: number | null; exercised: boolean; parent_portfolio_value: number | null; path_count: number; probability: number;
}

export interface TreeResponse {
  pi: number; price: number; direct_value: number | null; steps: number; nodes: TreeNodeOut[];
  market_maker: {
    path: string; ask: number; price: number; spread_kept: number; terminal_spot: number; liability: number; hedge_value: number; net: number;
    steps: { step: number; move: string | null; spot: number; delta_before: number; delta_after: number; shares_traded: number;
      trade_cash: number; cash_before: number; cash_after: number; option_value: number; hedge_value: number }[];
  };
}

export interface HedgeRequest {
  S0: number; K: number; T: number; r: number; q: number; sigma_implied: number; sigma_real: number; mu: number;
  n_rebalance: number; n_paths: number; option_type: "call" | "put"; hedge_vol: "implied" | "realized";
}

export interface HedgeResponse {
  premium: number; vega: number; gamma_theta_mean: number; locked: number; derman_kamal: number;
  pnl: { mean: number; sd: number; p05: number; p95: number; histogram: { edges: number[]; counts: number[] } };
  path: { spot: number[]; delta: number[]; pnl: number[]; gamma_theta: number[] };
  convergence: { n: number; sd: number; mean: number; derman_kamal: number }[];
  drift: { mu: number; mean: number }[];
  mismatch: { sigma_real: number; implied_hedge_mean: number; implied_hedge_sd: number; realized_hedge_mean: number;
    realized_hedge_sd: number; locked: number }[];
}

export interface HedgeBacktestResponse {
  rate: number; dividend_yield: number;
  rows: { date: string; spot: number; implied: number; realized: number; premium_pct: number; pnl_pct: number; gamma_theta_pct: number }[];
  summary: { n: number; mean_pnl_pct: number; hit_rate: number; worst_pct: number; best_pct: number; corr_gamma_theta: number | null;
    mean_implied: number; mean_realized: number };
}

export const theoryApi = {
  tree: (req: TreeRequest) => post<TreeResponse>("/api/theory/tree", req),
  hedge: (req: HedgeRequest) => post<HedgeResponse>("/api/theory/hedge", req),
  hedgeBacktest: (horizon: number, option_type: "call" | "put") =>
    request<HedgeBacktestResponse>(`/api/theory/hedge-backtest?horizon=${horizon}&option_type=${option_type}`),
};

export interface MeasureStats {
  mean: number; median: number; mode: number | null; sd: number; n?: number;
  quantiles: Record<string, number>; prob_below: Record<string, number>;
}

export interface MeasuresResponse {
  ticker: string; asof: string; days: number; mu_source: "history" | "capm" | "custom";
  S0: number; T: number; r: number; q: number; mu: number; sigma: number; forward: number; market_price_of_risk: number;
  density: { K: number[]; P: number[]; Q: number[]; Q_smile: number[]; smile_vol: number[] };
  checks: { mass: number; mean: number; forward: number; negative_mass: number; below_grid: number; above_grid: number };
  stats: { P: MeasureStats; Q: MeasureStats; Q_smile: MeasureStats; P_empirical?: MeasureStats };
  kernel: { K: number[]; smile: number[]; lognormal: number[] };
  fan: { quantiles: number[]; rows: { T: number; P: number[]; Q: number[]; Q_smile: number[] }[] } | null;
  empirical_hist?: { edges: number[]; density: number[] };
  drift: { history: number; history_se: number; history_years: number; realized_vol: number; capm: number; beta: number;
    equity_premium: number; custom: number };
  last_expiry_days: number;
}

export const measuresApi = {
  get: (ticker: string, days: number, mu_source: string, mu: number) =>
    request<MeasuresResponse>(`/api/theory/measures/${encodeURIComponent(ticker)}?days=${days}&mu_source=${mu_source}&mu=${mu}`),
};

export interface BrownianResponse {
  paths: { t: number[]; paths: number[][]; band: number[] };
  variations: { n: number; total_variation: number; total_variation_theory: number; quadratic_variation: number;
    quadratic_variation_sd: number; quadratic_variation_sd_theory: number }[];
  ito: { mean_left: number; mean_right: number; T: number; max_gap_left: number; max_gap_right: number; rms_gap_left: number;
    histogram: { edges: number[]; left: number[]; right: number[] };
    example: { t: number[]; B: number[]; left_running: number[]; ito_running: number[] } };
  martingales: { t: number[]; lambda: number; series: Record<string, { mean: number[]; se: number[]; martingale: boolean }> };
}

export interface GirsanovResponse {
  b: number[]; density_P: number[]; density_Q: number[]; weight: number[]; mean_weight: number; mean_weight_se: number;
  q_mean_by_weighting: number; q_mean_theory: number; prob_above_q_mean: number; theta: number; T: number;
}

export interface ImportanceRequest { S0: number; K: number; T: number; r: number; q: number; vol: number; product: "call" | "put" | "digital"; n_paths: number }

export interface ImportanceResponse {
  exact: number; theta_star: number; plain: { price: number; se: number }; importance: { price: number; se: number };
  variance_reduction: number | null; itm_probability: number;
  theta_grid: { theta: number; price: number; se: number }[];
  convergence: { n: number; plain: number; plain_se: number; importance: number; importance_se: number }[];
}

export const stochasticApi = {
  brownian: () => request<BrownianResponse>("/api/theory/brownian"),
  girsanov: (theta: number, T: number) => request<GirsanovResponse>(`/api/theory/girsanov?theta=${theta}&T=${T}`),
  importance: (req: ImportanceRequest) => post<ImportanceResponse>("/api/theory/importance", req),
};

// ----------------------------------------------------------------------------- Ornstein-Uhlenbeck and Vasicek

export type VasicekFreq = "monthly" | "weekly" | "daily";

export interface VasicekEstimate {
  n: number; dt: number; a: number; b: number; se_a: number; se_b: number; resid_sd: number; r2: number; mean_reverting: boolean;
  kappa: number | null; theta: number | null; sigma: number | null; se_kappa: number | null; se_theta: number | null;
  half_life: number | null; half_life_low: number | null; half_life_high: number | null;
  b_corrected: number; kappa_corrected: number | null; half_life_corrected: number | null;
  stationary_sd?: number; prob_negative_stationary?: number;
}

export interface VasicekWindow {
  start: number; first: string; n: number; mean: number; mean_reverting: boolean; b: number; se_b: number;
  kappa: number | null; theta: number | null; sigma: number | null; half_life: number | null; half_life_high: number | null;
}

export interface VasicekResponse {
  currency: "USD" | "EUR"; series: string; start: number; freq: VasicekFreq; dt: number; starts: number[]; first: string; last: string;
  history: { dates: string[]; rates: number[] };
  estimate: VasicekEstimate;
  windows: VasicekWindow[];
  simulation: null | {
    kappa_true: number; b_true: number; n: number; n_sims: number; b_mean: number; b_bias: number; b_bias_kendall: number;
    kappa_mean: number | null; kappa_median: number | null; kappa_q05: number | null; kappa_q95: number | null; share_no_reversion: number;
    hist: { edges: number[]; counts: number[]; beyond: number };
  };
  term_structure: null | {
    r0: number; sigma: number; asof: string; pillars: number[]; market_pillars: number[]; grid: number[]; market: number[];
    vasicek_q: number[]; vasicek_p: number[] | null;
    calibration: { kappa: number; theta: number; sigma: number; r0: number; rmse: number; max_abs_error: number; residuals: number[]; long_yield: number; half_life: number };
    theta_gap: number | null; term_premium_10y: number | null; p_rmse: number | null;
    prob_negative: Record<string, number> | null;
    fan: { t: number[]; market_forward: number[]; q_forward: number[]; q_mean: number[]; p_mean?: number[]; p_low?: number[]; p_high?: number[] };
  };
}

export const vasicekApi = {
  get: (currency: string, start: number | null, freq: VasicekFreq) =>
    request<VasicekResponse>(`/api/theory/vasicek?currency=${currency}&freq=${freq}${start ? `&start=${start}` : ""}`),
};

// ----------------------------------------------------------------------------- predictive regression (Stambaugh)

export interface Hist { edges: number[]; counts: number[] }

export interface PredictiveEstimate {
  n: number; alpha: number; beta: number; se_beta: number; t: number; r2: number; mu: number; rho: number; se_rho: number;
  half_life: number | null; sigma_u: number; sigma_v: number; corr_uv: number; gamma: number; rho_bias: number;
  beta_bias: number; beta_stambaugh: number; rho_ah: number; beta_ah: number; se_ah: number; t_ah: number; phi_ah: number;
}

export interface PredictiveBootstrap {
  n_boot: number; beta: number; t: number; p_one_sided: number; p_two_sided: number; beta_null_mean: number;
  beta_null_q05: number; beta_null_q95: number; t_crit_95: number; hist: Hist;
}

export interface StambaughSimulation {
  rho: number; corr: number; n: number; beta: number; n_sims: number; gamma: number;
  rho_hat_mean: number; rho_bias: number; rho_bias_kendall: number; beta_hat_mean: number; beta_bias: number; beta_bias_stambaugh: number;
  beta_hat_sd: number; beta_ah_mean: number; beta_ah_sd: number;
  size_ols_one_sided: number; size_ols_two_sided: number; size_ah_one_sided: number; size_ah_two_sided: number;
  t_ols_mean: number; t_ols_q95: number;
  beta_hist: { ols: Hist; ah: Hist }; t_hist: { ols: Hist; ah: Hist };
  scatter: { rho_err: number[]; beta_hat: number[] };
}

export interface DividendYieldWindow {
  start: number; first: string; n: number; beta: number; t: number; rho: number; corr_uv: number;
  beta_bias: number; beta_stambaugh: number; beta_ah: number; t_ah: number;
}

export interface DividendYieldResponse {
  start: number; starts: number[]; first: string; last: string;
  history: { months: string[]; dividend_yield: number[] };
  estimate: PredictiveEstimate; bootstrap: PredictiveBootstrap; windows: DividendYieldWindow[];
}

export interface SentimentPredictiveResponse {
  target: string; price_ticker: string; tickers: string[]; halflife: number; halflives: number[]; targets: string[];
  n_headlines: number; n_sessions_covered: number; first: string | null; last: string | null; n: number;
  series: { dates: string[]; raw: (number | null)[]; signal: (number | null)[]; count: number[]; return_next: (number | null)[] };
  estimate: PredictiveEstimate | null; bootstrap: PredictiveBootstrap | null;
}

export const stambaughApi = {
  simulate: (rho: number, corr: number, n: number) =>
    request<StambaughSimulation>(`/api/theory/stambaugh/simulate?rho=${rho}&corr=${corr}&n=${n}`),
  dividendYield: (start: number) => request<DividendYieldResponse>(`/api/theory/stambaugh/dividend-yield?start=${start}`),
  sentiment: (target: string, halflife: number) =>
    request<SentimentPredictiveResponse>(`/api/theory/stambaugh/sentiment?target=${encodeURIComponent(target)}&halflife=${halflife}`),
};

export type RfrIndex = "ESTR" | "SOFR";
export interface RfrInfo { name: string; currency: string; day_count: string; calendar: string; publication_lag: number; secured: boolean; spot_lag: number; pay_lag: number }
export interface RfrFixingsResponse {
  info: RfrInfo; dates: string[]; rates: number[]; last: { date: string; rate: number }; count: number;
  averages: Record<string, { dates: string[]; published: number[]; recomputed: number[] }>;
  recent: ({ date: string } & Record<string, { start: string; published: number; recomputed: number } | string>)[];
  worst: Record<string, number>;
  index_ratio: { start: string; end: string; published: number; recomputed: number; index_start: number; index_end: number } | null;
  provenance?: Provenance | null;
}
export interface OISRequest { index: RfrIndex; months: number; fixed_rate: number | null; notional: number; start: string | null }
export interface OISResponse {
  start: string; end: string; fixed_rate: number; par_rate: number; value: number; fixed_leg: number; float_leg: number; annuity: number; dv01: number;
  periods: { start: string; end: string; pay: string; accrual: number; float_rate: number; known: number; discount: number; fixed_cf: number; float_cf: number }[];
  par_curve: { tenor: number[]; par: number[]; zero: number[] }; seasoned: boolean; info: RfrInfo; last_fixing: string | null;
  provenance?: Provenance | null;
}
export interface RfrFuturesRequest { index: RfrIndex; a: number; sigma: number; quarterly: number; monthly: number }
export interface RfrFutureRow { label: string; start: string; end: string; t_start: number; t_end: number; forward: number; futures: number; convexity: number; price: number; known: number }
export interface RfrFuturesResponse { rows: { quarterly: RfrFutureRow[]; monthly: RfrFutureRow[] }; a: number; sigma: number; last_fixing: string | null; ho_lee: number; provenance?: Provenance | null }
export interface RfrConventionsResponse {
  indices: (RfrInfo & { ois: boolean })[];
  ois: { currency: string; index: string; spot_lag: number; period_months: number; day_count: string; pay_lag: number }[];
  spreads: { currency: string; ibor: string; tenor: string; overnight: string; spread_bp: number; from: string; fixed: string }[];
  rates: { currency: string; tenor: string; index: string; start: string; end: string; compounded: number; spread_bp: number; fallback: number }[];
}
export const rfrApi = {
  fixings: (index: RfrIndex) => request<RfrFixingsResponse>(`/api/rfr/fixings?index=${index}`),
  ois: (req: OISRequest) => post<OISResponse>("/api/rfr/ois", req),
  futures: (req: RfrFuturesRequest) => post<RfrFuturesResponse>("/api/rfr/futures", req),
  conventions: () => request<RfrConventionsResponse>("/api/rfr/conventions"),
};

// ----------------------------------------------------------------------------- course page (/learn)

export interface LearnContract {
  ticker: string; name: string; asof: string; spot: number; strike: number; expiry: string; days: number; T: number;
  r: number; q: number; vol_realized: number;
  call: { bid: number; ask: number; mid: number; vendor_iv: number | null };
  put: { bid: number; ask: number; mid: number } | null;
}
export interface LearnPayoff {
  contract: LearnContract; spots: number[]; call_payoff: number[]; call_profit: number[]; call_breakeven: number;
  put_payoff?: number[]; put_profit?: number[]; put_breakeven?: number;
  scenarios: { move: number; spot: number; call_payoff: number; call_profit: number }[];
}
export interface OnePeriodRequest { S0: number; u: number; d: number; R: number; K: number; option_type: "call" | "put"; p: number }
export interface LearnOnePeriod {
  S0: number; Su: number; Sd: number; Vu: number; Vd: number; R: number; K: number; delta: number; bond: number;
  price: number; pi: number; check_up: number; check_down: number; p: number; naive: number;
  naive_curve: { p: number; value: number }[];
}
export interface BSBreakdown {
  spot: number; strike: number; t: number; r: number; q: number; vol: number; phi: number; log_moneyness: number;
  drift_term: number; vol_sqrt_t: number; d1: number; d2: number; n_d1: number; n_d2: number; disc_q: number;
  disc_r: number; forward: number; share_leg: number; cash_leg: number; price: number; delta: number;
}
export interface LearnBlackScholes {
  contract: LearnContract; vol: number; vol_source: string; breakdown: BSBreakdown; put: number;
  tree: { steps: number; price: number }[];
}
export interface LearnImplied {
  contract: LearnContract; market_price: number; model_price: number; vol_realized: number; implied: number;
  steps: { lo: number; hi: number; mid: number; price_mid: number; target: number }[];
  price_vs_vol: { vol: number; price: number }[];
  smile: { strike: number; moneyness: number; iv: number; option_type: string }[];
}
export interface LearnGreeks {
  contract: LearnContract; vol: number; price: number;
  greeks: { delta: number; gamma: number; vega: number; theta: number; rho: number };
  checks: { greek: string; bump: string; predicted: number; first_order: number; actual: number }[];
  spots: number[];
  profiles: { days: number; delta: number[]; gamma: number[] }[];
  hedge: { theta_income: number; carry: number; moves: number[]; naked: number[]; hedged: number[]; approx: number[]; breakeven_move: number };
}
export interface LearnRates {
  asof: string; source: string; currency: string;
  pillars: { tenor: number; par: number; df: number; zero: number; kind: string }[];
  bootstrap: { r6: number; df6: number; c1: number; df1: number; df1_curve: number } | null;
  grid: number[]; zero: number[]; forward: (number | null)[];
  bond: { maturity: number; coupon: number; price: number; ytm: number; modified_duration: number; convexity: number; dv01: number;
    cashflows: { t: number; amount: number; df: number; pv: number }[] };
  shifts: number[]; full: number[]; duration_approx: number[]; convexity_approx: number[];
  compare: { maturity: number; coupon: number; modified_duration: number; change_100bp: number }[];
}
export const learnApi = {
  payoff: (ticker = "SPY") => request<LearnPayoff>(`/api/learn/payoff?ticker=${encodeURIComponent(ticker)}`),
  onePeriod: (r: OnePeriodRequest) =>
    request<LearnOnePeriod>(`/api/learn/one-period?S0=${r.S0}&u=${r.u}&d=${r.d}&R=${r.R}&K=${r.K}&option_type=${r.option_type}&p=${r.p}`),
  blackScholes: (vol?: number, ticker = "SPY") =>
    request<LearnBlackScholes>(`/api/learn/black-scholes?ticker=${encodeURIComponent(ticker)}${vol ? `&vol=${vol}` : ""}`),
  implied: (ticker = "SPY") => request<LearnImplied>(`/api/learn/implied?ticker=${encodeURIComponent(ticker)}`),
  rates: (maturity = 10) => request<LearnRates>(`/api/learn/rates?maturity=${maturity}`),
  greeks: (ticker = "SPY") => request<LearnGreeks>(`/api/learn/greeks?ticker=${encodeURIComponent(ticker)}`),
};
