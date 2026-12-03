import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { creditApi, type BasisRequest, type Currency, type UnwindRequest } from "../api/client";
import { EChart } from "../components/EChart";
import { Card, Check, ErrorBox, InfoBox, NumberField, Segmented, SelectField, Skeleton, Stat } from "../components/ui";
import { CDS_PRESETS as PRESETS, CDS_TENORS as TENORS } from "../lib/credit";
import { money, num, signedMoney } from "../lib/format";
import { useDebounced } from "../lib/hooks";
import { tr } from "../lib/i18n";
import type { ChartPalette } from "../lib/theme";
import { bps, Explainer } from "./Credit";
import { ProvenancePanel } from "../components/ProvenancePanel";

/** Credit desk: unwind of an existing CDS (RPV01, P&L attribution) and CDS-bond basis. */

// room for the legend (two rows when narrow) and the axis name; containLabel keeps the tick labels inside
const GRID = { left: 8, right: 18, top: 56, bottom: 26, containLabel: true };
const NOTE = { whiteSpace: "normal", textAlign: "left", minWidth: 180 } as const;
const flat = (s: number) => TENORS.map(() => s);
const years = (t: number) => tr(`${t} an${t > 1 ? "s" : ""}`, `${t} year${t > 1 ? "s" : ""}`);
const sbp = (x: number | null | undefined) => (x == null ? "—" : `${x > 0 ? "+" : ""}${num(x, 1)} bp`);
const spts = (x: number | null | undefined) => (x == null ? "—" : `${x > 0 ? "+" : ""}${num(x, 2)}`);
const RATE = (currency: Currency) => ({ mode: "curve" as const, currency, flat_rate: 0.03 });

function SpreadGrid({ values, onChange }: { values: number[]; onChange: (v: number[]) => void }) {
  return (
    <div className="tenor-grid">
      {TENORS.map((t, i) => (
        <NumberField key={t} label={years(t)} value={values[i]} suffix="bp" min={0.01} digits={2}
          onChange={(v) => onChange(values.map((s, j) => (j === i ? v : s)))} />
      ))}
    </div>
  );
}

// ----------------------------------------------------------------------------- unwind

type Scenario = "carrefour" | "orange" | "bbb" | "custom";
const SCENARIOS: Record<Exclude<Scenario, "custom">, Partial<UnwindRequest>> = {
  carrefour: { entry_spreads_bp: flat(400), spreads_bp: flat(300), maturity: 5, elapsed: 1, coupon_bp: null, recovery: 0.4, side: "buyer" },
  orange: { entry_spreads_bp: flat(300), spreads_bp: flat(200), maturity: 5, elapsed: 1, coupon_bp: null, recovery: 0.4, side: "buyer" },
  bbb: { entry_spreads_bp: PRESETS.bbb.spreads, spreads_bp: PRESETS.bb.spreads, maturity: 5, elapsed: 1, coupon_bp: 100, recovery: 0.4, side: "buyer" },
};

export function UnwindPage() {
  const [scenario, setScenario] = useState<Scenario>("carrefour");
  const [req, setReq] = useState<UnwindRequest>({
    tenors: TENORS, recovery: 0.4, rate: RATE("EUR"), entry_spreads_bp: flat(400), spreads_bp: flat(300),
    maturity: 5, elapsed: 1, coupon_bp: null, notional: 10_000_000, side: "buyer",
  });
  const set = (patch: Partial<UnwindRequest>) => { setScenario("custom"); setReq((r) => ({ ...r, ...patch })); };
  const pick = (s: Scenario) => { setScenario(s); if (s !== "custom") setReq((r) => ({ ...r, ...SCENARIOS[s] })); };
  const debounced = useDebounced(req);
  const { data, error, isFetching } = useQuery({ queryKey: ["cds-unwind", debounced], queryFn: () => creditApi.unwind(debounced), placeholderData: keepPreviousData, retry: false });
  const ccy = req.rate.currency;
  const m = (x: number | undefined) => (x === undefined ? "—" : signedMoney(x, ccy));

  const ladderOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID,
    tooltip: { trigger: "axis", valueFormatter: (v: number) => money(v, ccy) },
    xAxis: { type: "value", min: "dataMin", max: "dataMax", name: tr("mouvement parallèle des spreads (bp)", "parallel spread move (bp)"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", axisLabel: { formatter: (v: number) => `${num(v / 1000, 0)}k` } },
    series: [
      { type: "line", name: tr("Réévaluation exacte", "Exact revaluation"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.5 }, data: data?.ladder.map((l) => [l.shift_bp, l.exact]) ?? [] },
      { type: "line", name: tr("Droite de pente RPV01", "Straight line of slope RPV01"), showSymbol: false, color: p.series[1], lineStyle: { width: 2, type: "dashed" }, data: data?.ladder.map((l) => [l.shift_bp, l.linear]) ?? [] },
    ],
  }), [data, ccy]);

  const offsetOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID,
    tooltip: { trigger: "axis", valueFormatter: (v: number) => money(v, ccy) },
    xAxis: { type: "value", min: 0, max: data?.remaining ?? "dataMax", name: tr("date du défaut (années)", "default time (years)"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", axisLabel: { formatter: (v: number) => `${num(v / 1000, 0)}k` } },
    series: [
      { type: "line", name: tr("Position opposée", "Offsetting trade"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.5 }, data: data?.offset.tau.map((t, i) => [t, data.offset.pv[i]]) ?? [] },
      { type: "line", name: tr("Unwind immédiat", "Immediate unwind"), showSymbol: false, color: p.series[1], lineStyle: { width: 2, type: "dashed" }, data: data ? [[0, data.clean], [data.remaining, data.clean]] : [] },
    ],
  }), [data, ccy]);

  const rows: [string, number | undefined, string][] = [
    [tr("Portage (prime payée et courue)", "Carry (premium paid and accrued)"), data?.carry, tr("coupon × temps écoulé, en ACT/360", "coupon × elapsed time, ACT/360")],
    [tr("Roll-down", "Roll-down"), data?.rolldown, tr("la maturité raccourcit, courbe d'entrée inchangée", "maturity shortens, entry curve unchanged")],
    [tr("Mouvement de spread : 1er ordre", "Spread move: first order"), data?.spread_linear, tr("variation du spread × RPV01 de la courbe d'entrée", "spread change × RPV01 on the entry curve")],
    [tr("Mouvement de spread : convexité", "Spread move: convexity"), data?.spread_convexity, tr("le RPV01 change avec le spread", "RPV01 changes with the spread")],
  ];
  return (
    <div className="split">
      <div className="sticky">
        <Card title={tr("Paramètres", "Parameters")}>
          <div className="form">
            <SelectField label={tr("Exemple", "Example")} value={scenario} onChange={pick} options={[
              { value: "carrefour", label: "Carrefour : 400 → 300 bp" }, { value: "orange", label: "Orange : 300 → 200 bp" },
              { value: "bbb", label: tr("Dégradation BBB → BB", "Downgrade BBB → BB") }, { value: "custom", label: tr("Personnalisé", "Custom") }]} />
            <Segmented value={req.side} onChange={(side) => set({ side })}
              options={[{ value: "buyer", label: tr("Acheteur", "Buyer") }, { value: "seller", label: tr("Vendeur", "Seller") }]} />
            <div className="form-group-title">{tr("Spreads à l'entrée", "Spreads at entry")}</div>
            <SpreadGrid values={req.entry_spreads_bp} onChange={(entry_spreads_bp) => set({ entry_spreads_bp })} />
            <div className="form-group-title">{tr("Spreads aujourd'hui", "Spreads today")}</div>
            <SpreadGrid values={req.spreads_bp} onChange={(spreads_bp) => set({ spreads_bp })} />
            <div className="form-sep" />
            <div className="form-row">
              <NumberField label={tr("Maturité initiale", "Original maturity")} value={req.maturity} suffix={tr("ans", "years")} min={0.25} max={30} digits={2} onChange={(maturity) => set({ maturity })} />
              <NumberField label={tr("Temps écoulé", "Elapsed time")} value={req.elapsed} suffix={tr("ans", "years")} min={0} max={30} digits={2} onChange={(elapsed) => set({ elapsed })} />
            </div>
            <div className="form-row">
              <SelectField label="Coupon" value={req.coupon_bp ?? 0} onChange={(c) => set({ coupon_bp: Number(c) || null })} options={[
                { value: 0, label: tr("Au pair (S₀)", "Par (S₀)") }, { value: 100, label: "100 bp" }, { value: 500, label: "500 bp" }]} />
              <NumberField label={tr("Recouvrement", "Recovery")} value={req.recovery} suffix="%" scale={100} min={0} max={0.95} digits={0} onChange={(recovery) => set({ recovery })} />
            </div>
            <div className="form-row">
              <NumberField label={tr("Nominal", "Notional")} value={req.notional} suffix={ccy === "EUR" ? "€" : "$"} min={1} digits={0} onChange={(notional) => set({ notional })} />
              <Segmented label={tr("Devise", "Currency")} value={ccy} onChange={(c) => set({ rate: RATE(c) })} options={[{ value: "USD", label: "USD" }, { value: "EUR", label: "EUR" }]} />
            </div>
          </div>
        </Card>
      </div>
      <div className="grid">
        <ErrorBox error={error} />
        <Explainer>
          {tr(<>
            Une fois signé, un CDS ne vaut plus zéro : le spread bouge et la maturité raccourcit. Sa valeur pour l'acheteur de
            protection est <b>(S(t) − coupon) × RPV01</b>, où le RPV01 est la valeur d'une prime de 1 par an versée jusqu'à l'échéance
            ou au défaut. Acheter à 400 bp quand le marché est à 300 bp, c'est payer 100 bp de trop par an : la position perd.
          </>, <>
            Once signed, a CDS is no longer worth zero: the spread moves and the maturity shortens. Its value to the protection
            buyer is <b>(S(t) − coupon) × RPV01</b>, where the RPV01 is the value of a premium of 1 a year paid until maturity or
            default. Having bought at 400 bp when the market is at 300 bp means overpaying 100 bp a year: the position loses.
          </>)}
        </Explainer>
        <div className="grid cols-4">
          <Stat label={tr("Spread : entrée → jour", "Spread: entry → today")} value={data ? `${num(data.par_entry_bp, 0)} → ${num(data.par_now_bp, 0)} bp` : "—"} foot={data ? tr(`Coupon ${num(data.coupon_bp, 0)} bp`, `Coupon ${num(data.coupon_bp, 0)} bp`) : undefined} busy={isFetching} />
          <Stat label="RPV01" value={num(data?.rpv01, 3)} foot={data ? tr(`${num(data.remaining, 2)} ans restants`, `${num(data.remaining, 2)} years left`) : undefined} busy={isFetching} />
          <Stat label={tr("Valeur d'unwind (clean)", "Unwind value (clean)")} value={m(data?.clean)} foot={data ? tr(`Dirty ${m(data.dirty)}, couru ${m(data.accrued)}`, `Dirty ${m(data.dirty)}, accrued ${m(data.accrued)}`) : undefined} busy={isFetching} />
          <Stat label={tr("P&L depuis l'entrée", "P&L since entry")} value={m(data?.total)} foot={tr("Portage compris", "Carry included")} busy={isFetching} />
        </div>
        <Card title={tr("D'où vient le P&L", "Where the P&L comes from")} flush>
          {data ? (
            <div className={`table-wrap${isFetching ? " busy" : ""}`}>
              <table className="data">
                <thead><tr><th>{tr("Effet", "Effect")}</th><th>{tr("Montant", "Amount")}</th><th style={NOTE}>{tr("Lecture", "Meaning")}</th></tr></thead>
                <tbody>
                  {rows.map(([label, v, note]) => <tr key={label}><td className="strong">{label}</td><td>{m(v)}</td><td className="muted" style={NOTE}>{note}</td></tr>)}
                  <tr><td className="strong">Total</td><td className="strong">{m(data.total)}</td><td className="muted" style={NOTE}>{tr(`clean − valeur d'entrée (${m(data.entry_value)}) + portage`, `clean − entry value (${m(data.entry_value)}) + carry`)}</td></tr>
                </tbody>
              </table>
            </div>
          ) : <div className="card-body"><Skeleton height={160} /></div>}
        </Card>
        <ProvenancePanel p={data?.provenance} busy={isFetching} />
        <div className="grid cols-2">
          <Card title={tr("Valeur si les spreads bougent encore", "Value if spreads move again")}>
            {data ? <EChart option={ladderOption} height={320} ariaLabel={tr("Valeur d'unwind selon le mouvement des spreads", "Unwind value against the spread move")} /> : <Skeleton height={300} />}
          </Card>
          <Card title={tr("Unwind ou position opposée ?", "Unwind or offsetting trade?")}>
            {data ? <EChart option={offsetOption} height={320} ariaLabel={tr("Valeur de la position opposée selon la date du défaut", "Value of the offsetting trade by default time")} /> : <Skeleton height={300} />}
          </Card>
        </div>
        <InfoBox>
          {tr("Dénouer avec la contrepartie règle la valeur d'unwind tout de suite. Prendre la position opposée annule la protection et laisse un flux de S(t) − coupon jusqu'à l'échéance ou au défaut : même valeur en moyenne, mais le montant final dépend de la date du défaut, et il reste deux contreparties. Les deux dates utilisent la courbe de taux du jour, donc aucun effet de taux n'apparaît dans le P&L.",
            "Unwinding with the counterparty settles the unwind value at once. An offsetting trade cancels the protection and leaves a stream of S(t) − coupon until maturity or default: the same value on average, but the final amount depends on the default time, and two counterparties remain. Both dates use today's rate curve, so no rate effect shows in the P&L.")}
        </InfoBox>
        <HeldPositions />
      </div>
    </div>
  );
}

function HeldPositions() {
  const { data, error } = useQuery({ queryKey: ["cds-unwind-positions"], queryFn: creditApi.unwindPositions, staleTime: 0, retry: false });
  return (
    <Card title={tr("Mes CDS en portefeuille", "My portfolio CDS")} flush>
      {error ? <div className="card-body"><ErrorBox error={error} /></div> : !data ? <div className="card-body"><Skeleton height={80} /></div> : data.positions.length === 0 ? (
        <div className="card-body muted">{tr("Aucun CDS en portefeuille.", "No CDS in the portfolio.")} <Link to="/portfolio/positions">{tr("Ajouter une position →", "Add a position →")}</Link></div>
      ) : (
        <>
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th>Position</th><th>Coupon</th><th>{tr("Spread du jour", "Spread today")}</th><th>RPV01</th><th>{tr("Unwind (dirty)", "Unwind (dirty)")}</th><th>{tr("P&L de prix", "Price P&L")}</th><th>{tr("Portage", "Carry")}</th><th>Total</th></tr></thead>
              <tbody>
                {data.positions.map((p) => (
                  <tr key={p.id}>
                    <td className="strong">{p.label}<div className="muted">{p.side === "buyer" ? tr("achat", "long protection") : tr("vente", "short protection")} {money(p.notional, p.currency)} · {tr(`${p.held_days} j`, `${p.held_days} d`)}</div></td>
                    {p.error ? <td colSpan={7} className="muted">{p.error}</td> : (
                      <><td>{num(p.coupon_bp, 0)} bp</td><td>{bps(p.par_bp)}</td><td>{num(p.rpv01, 3)}</td>
                        <td>{signedMoney(p.dirty, p.currency)}</td><td>{signedMoney(p.price_pnl, p.currency)}</td><td>{signedMoney(p.carry, p.currency)}</td><td className="strong">{signedMoney(p.total, p.currency)}</td></>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted chart-note" style={{ padding: "0 16px 12px" }}>{tr("Avec la courbe de spreads enregistrée dans chaque position (modifiable depuis le portefeuille). Portage compté depuis la date d'ajout ; le P&L de la page Portefeuille ne contient que l'effet prix.",
            "Uses the spread curve stored in each position (editable from the portfolio). Carry counts from the date added; the Portfolio page's P&L only contains the price effect.")}</p>
        </>
      )}
    </Card>
  );
}

// ----------------------------------------------------------------------------- CDS-bond basis

export function BasisPage() {
  const [preset, setPreset] = useState("bbb");
  const [req, setReq] = useState<BasisRequest>({
    tenors: TENORS, recovery: 0.4, rate: RATE("USD"), spreads_bp: PRESETS.bbb.spreads, maturity: 5, coupon_rate: 0.05,
    frequency: 2, clean_price: null, funding_bp: 0, hedge: "face",
  });
  const set = (patch: Partial<BasisRequest>) => setReq((r) => ({ ...r, ...patch }));
  const debounced = useDebounced(req);
  const { data, error, isFetching } = useQuery({ queryKey: ["cds-basis", debounced], queryFn: () => creditApi.basis(debounced), placeholderData: keepPreviousData, retry: false });
  const pk = data?.package;

  const sweepOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID,
    tooltip: { trigger: "axis", valueFormatter: (v: number | null) => sbp(v) },
    xAxis: { type: "value", min: "dataMin", max: "dataMax", axisLabel: { formatter: (v: number) => num(v, 1), showMinLabel: false, showMaxLabel: false }, name: tr("prix clean de l'obligation", "bond clean price"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", axisLabel: { formatter: (v: number) => `${num(v, 0)} bp` } },
    series: ([["z", "z-spread"], ["asw", "asset swap"], ["pecs", "PECS"]] as const).map(([k, name], i) => ({
      type: "line", name: `${tr("Base", "Basis")} ${name}`, showSymbol: false, color: p.series[i], lineStyle: { width: k === "pecs" ? 2.5 : 1.8, type: k === "pecs" ? "solid" : "dashed" },
      data: data?.sweep.map((s) => [s.clean, s[k]]) ?? [],
      ...(i === 0 && data ? { markLine: { silent: true, symbol: "none", lineStyle: { color: p.muted, type: "dotted" }, label: { show: false }, data: [{ xAxis: data.clean }, { yAxis: 0 }] } } : {}),
    })),
  }), [data]);

  const packageOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID,
    tooltip: { trigger: "axis", valueFormatter: (v: number) => spts(v) },
    xAxis: { type: "value", min: 0, max: "dataMax", axisLabel: { formatter: (v: number) => num(v, 1), showMaxLabel: false }, name: tr("date du défaut (années)", "default time (years)"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => num(v, 1) } },
    series: [
      { type: "line", name: tr("Défaut à cette date", "Default at that time"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.2 }, data: pk?.tau.map((t, i) => [t, pk.npv[i]]) ?? [] },
      { type: "line", name: tr("Pas de défaut", "No default"), showSymbol: false, color: p.series[1], lineStyle: { width: 2, type: "dashed" }, data: pk ? [[0, pk.survival], [pk.tau[pk.tau.length - 1], pk.survival]] : [] },
      { type: "line", name: tr("Espérance", "Expectation"), showSymbol: false, color: p.series[2], lineStyle: { width: 2, type: "dotted" }, data: pk ? [[0, pk.expected], [pk.tau[pk.tau.length - 1], pk.expected]] : [] },
    ],
  }), [pk]);

  const measures: [string, number | null | undefined, number | null | undefined, string][] = [
    ["Z-spread", data?.z_bp, data?.basis_z_bp, tr("écart parallèle (continu) sur la courbe zéro ; ignore le recouvrement", "parallel (continuous) shift of the zero curve; ignores recovery")],
    [tr("Asset swap au pair", "Par asset swap"), data?.asw_bp, data?.basis_asw_bp, tr("marge sur le taux variable quand on échange le coupon", "margin over floating when the coupon is swapped")],
    [tr("PECS (CDS équivalent)", "PECS (equivalent CDS)"), data?.pecs_bp, data?.basis_pecs_bp, tr("spread CDS de la courbe de défaut qui redonne le prix de l'obligation : comparaison à armes égales", "CDS spread of the default curve that reprices the bond: the like-for-like comparison")],
  ];
  return (
    <div className="split">
      <div className="sticky">
        <Card title={tr("Paramètres", "Parameters")}>
          <div className="form">
            <div className="form-group-title">{tr("Courbe CDS de l'émetteur", "Issuer CDS curve")}</div>
            <SelectField label={tr("Profil de crédit", "Credit profile")} value={preset}
              onChange={(k) => { setPreset(k); if (PRESETS[k]) set({ spreads_bp: PRESETS[k].spreads, recovery: PRESETS[k].recovery }); }}
              options={[...Object.entries(PRESETS).map(([value, p]) => ({ value, label: p.label })), { value: "custom", label: tr("Personnalisée", "Custom") }]} />
            <SpreadGrid values={req.spreads_bp} onChange={(spreads_bp) => { setPreset("custom"); set({ spreads_bp }); }} />
            <div className="form-row">
              <NumberField label={tr("Recouvrement", "Recovery")} value={req.recovery} suffix="%" scale={100} min={0} max={0.95} digits={0} onChange={(recovery) => set({ recovery })} />
              <Segmented label={tr("Devise", "Currency")} value={req.rate.currency} onChange={(c) => set({ rate: RATE(c) })} options={[{ value: "USD", label: "USD" }, { value: "EUR", label: "EUR" }]} />
            </div>
            <div className="form-sep" />
            <div className="form-group-title">{tr("Obligation", "Bond")}</div>
            <div className="form-row">
              <NumberField label={tr("Maturité", "Maturity")} value={req.maturity} suffix={tr("ans", "years")} min={0.25} max={30} digits={2} onChange={(maturity) => set({ maturity })} />
              <NumberField label="Coupon" value={req.coupon_rate} suffix="%" scale={100} min={0} max={0.3} digits={3} onChange={(coupon_rate) => set({ coupon_rate })} />
            </div>
            <SelectField label={tr("Fréquence", "Frequency")} value={req.frequency} onChange={(f) => set({ frequency: Number(f) })} options={[
              { value: 1, label: tr("Annuelle", "Annual") }, { value: 2, label: tr("Semestrielle", "Semi-annual") }, { value: 4, label: tr("Trimestrielle", "Quarterly") }]} />
            <Check label={tr("Prix déduit de la courbe CDS", "Price implied by the CDS curve")} checked={req.clean_price === null}
              onChange={(v) => set({ clean_price: v ? null : data ? Number(data.model_clean.toFixed(3)) : 100 })} />
            {req.clean_price !== null && (
              <>
                <NumberField label={tr("Prix clean de marché", "Market clean price")} value={req.clean_price} min={1} max={300} digits={3} step={0.5} onChange={(clean_price) => set({ clean_price })} />
                <button type="button" className="btn" disabled={!data} onClick={() => data && set({ clean_price: Number((data.model_clean - 2).toFixed(3)) })}>{tr("Décoter de 2 points", "Cheapen by 2 points")}</button>
              </>
            )}
            <div className="form-sep" />
            <div className="form-group-title">{tr("Montage : obligation + protection", "Package: bond + protection")}</div>
            <Segmented value={req.hedge} onChange={(hedge) => set({ hedge })} options={[{ value: "face", label: tr("Nominal 100", "Notional 100") }, { value: "neutral", label: tr("Neutre au défaut", "Default-neutral") }]} />
            <NumberField label={tr("Coût de financement au-dessus de la courbe", "Funding cost over the curve")} value={req.funding_bp} suffix="bp" min={-500} max={2000} digits={0} onChange={(funding_bp) => set({ funding_bp })} />
          </div>
        </Card>
      </div>
      <div className="grid">
        <ErrorBox error={error} />
        <Explainer>
          {tr(<>
            Acheter une obligation et acheter la protection CDS du même émetteur revient à détenir un titre sans risque de crédit. Le
            spread du CDS et celui de l'obligation devraient donc coïncider. Leur écart est la <b>base = CDS − spread de l'obligation</b>.
            Base négative : l'obligation paie plus que la protection ne coûte (« negative basis trade »).
          </>, <>
            Buying a bond and buying CDS protection on the same issuer amounts to holding a credit-risk-free security. The CDS
            spread and the bond's spread should therefore match. Their gap is the <b>basis = CDS − bond spread</b>. Negative
            basis: the bond pays more than the protection costs (the negative basis trade).
          </>)}
        </Explainer>
        <div className="grid cols-4">
          <Stat label={tr("Spread CDS", "CDS spread")} value={bps(data?.cds_bp)} foot={tr("À la maturité de l'obligation", "At the bond's maturity")} busy={isFetching} />
          <Stat label={tr("Base (PECS)", "Basis (PECS)")} value={sbp(data?.basis_pecs_bp)} foot={data?.pecs_bp === null ? tr("Aucune intensité ne redonne ce prix", "No intensity reprices this bond") : tr("CDS − CDS équivalent", "CDS − equivalent CDS")} busy={isFetching} />
          <Stat label={tr("Prix clean", "Clean price")} value={num(data?.clean, 3)} foot={data ? tr(`Déduit du CDS : ${num(data.model_clean, 3)}`, `CDS-implied: ${num(data.model_clean, 3)}`) : undefined} busy={isFetching} />
          <Stat label={tr("Décote sur le prix CDS", "Cheapness to CDS price")} value={data ? `${spts(data.model_clean - data.clean)} pts` : "—"} foot={data ? tr(`Sans risque : ${num(data.riskless_clean, 3)}`, `Risk-free: ${num(data.riskless_clean, 3)}`) : undefined} busy={isFetching} />
        </div>
        <Card title={tr("Trois mesures du spread de l'obligation", "Three measures of the bond's spread")} flush>
          <div className={`table-wrap${isFetching ? " busy" : ""}`}>
            <table className="data">
              <thead><tr><th>{tr("Mesure", "Measure")}</th><th>Spread</th><th>{tr("Base", "Basis")}</th><th style={NOTE}>{tr("Lecture", "Meaning")}</th></tr></thead>
              <tbody>{measures.map(([l, s, b, n]) => <tr key={l}><td className="strong">{l}</td><td>{s == null ? "—" : bps(s)}</td><td>{sbp(b)}</td><td className="muted" style={NOTE}>{n}</td></tr>)}</tbody>
            </table>
          </div>
        </Card>
        <ProvenancePanel p={data?.provenance} busy={isFetching} />
        <div className="grid cols-2">
          <Card title={tr("Base selon le prix de l'obligation", "Basis against the bond price")}>
            {data ? <EChart option={sweepOption} height={320} ariaLabel={tr("Base selon le prix de l'obligation, pour trois mesures", "Basis against the bond price, for three measures")} /> : <Skeleton height={300} />}
          </Card>
          <Card title={tr("Montage : gain actualisé (points)", "Package: discounted gain (points)")}>
            {pk ? <EChart option={packageOption} height={320} ariaLabel={tr("Gain du montage selon la date du défaut", "Package gain by default time")} /> : <Skeleton height={300} />}
          </Card>
        </div>
        <div className="grid cols-4">
          <Stat label={tr("Protection achetée", "Protection bought")} value={num(pk?.hedge, 2)} foot={pk ? tr(`Neutre au défaut : ${num(pk.neutral_hedge, 2)}`, `Default-neutral: ${num(pk.neutral_hedge, 2)}`) : undefined} busy={isFetching} />
          <Stat label={tr("Défaut immédiat", "Default now")} value={spts(pk?.default_now)} foot={tr("Points, pour 100 de nominal", "Points, per 100 of face")} busy={isFetching} />
          <Stat label={tr("Pas de défaut", "No default")} value={spts(pk?.survival)} foot={tr("Porté à l'échéance", "Held to maturity")} busy={isFetching} />
          <Stat label={tr("Espérance", "Expectation")} value={spts(pk?.expected)} foot={tr("Sous les probabilités du CDS", "Under CDS-implied probabilities")} busy={isFetching} />
        </div>
        <InfoBox>
          {tr("Ce n'est pas un arbitrage pur : la base existe pour de bonnes raisons. Le CDS mesure la perte depuis le pair, l'obligation depuis son prix ; l'acheteur de protection peut livrer l'obligation la moins chère (pousse la base vers le haut) ; il faut financer l'obligation, parfois bien au-dessus de la courbe (pousse la base vers le bas) ; vendre à découvert une obligation est difficile ; s'ajoutent le risque de contrepartie, la liquidité et la fiscalité. Les prix et spreads sont saisis ; la courbe d'actualisation est celle des emprunts d'État, pas des swaps, ce qui décale les spreads affichés.",
            "This is not a pure arbitrage: the basis exists for good reasons. The CDS measures the loss from par, the bond from its price; the protection buyer may deliver the cheapest bond (pushes the basis up); the bond must be funded, sometimes well above the curve (pushes the basis down); shorting a corporate bond is hard; add counterparty risk, liquidity and tax. Prices and spreads are user inputs; the discount curve is the government curve, not swaps, which shifts the displayed spreads.")}
        </InfoBox>
      </div>
    </div>
  );
}
