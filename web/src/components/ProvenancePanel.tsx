import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { money, num, pct } from "../lib/format";
import { locale, tr } from "../lib/i18n";
import { Formula } from "./Formula";
import { Card, Segmented } from "./ui";

/** Generic "where do these numbers come from?" panel: renders the `provenance` block of a pricing response
 *  (api/provenance.py). Numbers inside texts arrive as arguments and are formatted here, in the reader's language. */

export interface PArg { v: number | string | null; k: "num" | "pct" | "bp" | "money" | "date" | "str"; d?: number; c?: string }
export interface PText { t: [string, string]; a?: PArg[] }
export type PSource = "market" | "estimated" | "typed" | "contract" | "model" | "assumption";
export interface Provenance {
  intro: PText | null;
  inputs: { label: PText | PArg; value: PArg; source: PSource; detail: PText | null }[];
  steps: { label: PText | PArg; formula: string; value: PArg | PText }[];
  greeks: { label: PText | PArg; formula: string; value: PArg | PText }[];
  methods: { name: PText; value: PArg | null; how: PText; settings: PText; greeks: PText | null; why: PText; doc: string | null }[];
  checks: { label: PText; formula: string; values: PText; ok: boolean; note: PText | null }[];
  notes: PText | null;
  doc: string | null;
}

const SOURCE: Record<PSource, [string, string]> = {
  market: ["Marché", "Market"], estimated: ["Estimé", "Estimated"], typed: ["Saisi", "Typed"], contract: ["Contrat", "Contract"],
  model: ["Modèle", "Model"], assumption: ["Hypothèse", "Assumption"],
};

export function fmt(a: PArg): string {
  if (a.v === null || a.v === undefined) return "—";
  if (a.k === "str") return String(a.v);
  if (a.k === "date") return new Date(`${a.v}T12:00:00Z`).toLocaleDateString(locale(), { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  const v = Number(a.v);
  if (a.k === "pct") return pct(v, a.d ?? 2);
  if (a.k === "bp") return `${num(v * 1e4, a.d ?? 1)} bp`;
  if (a.k === "money") return Math.abs(v) >= 1e6 ? money(v, a.c ?? "EUR", 0) : `${num(v, a.d ?? 2)} ${a.c === "EUR" ? "€" : a.c === "USD" ? "$" : a.c ?? ""}`.trim();
  return num(v, a.d ?? 4);
}

function isText(x: PText | PArg): x is PText {
  return (x as PText).t !== undefined;
}

/** A bilingual text with {0}, {1}... replaced by formatted values; ^{..} and _{..} become super/subscripts. */
export function T({ x }: { x: PText | PArg | null | undefined }) {
  if (!x) return null;
  if (!isText(x)) return <>{fmt(x)}</>;
  const s = tr(x.t[0], x.t[1]).replace(/\{(\d+)\}/g, (_, i) => (x.a?.[Number(i)] ? fmt(x.a[Number(i)]) : ""));
  return <Formula text={s} />;
}

/** Link to a methodology section by its number: the documentation page resolves "#s8.2". */
export function DocLink({ section, children }: { section: string; children?: ReactNode }) {
  return <Link to={`/documentation#s${section}`}>{children ?? `§${section}`}</Link>;
}

type Tab = "inputs" | "calc" | "methods" | "checks";

export function ProvenancePanel({ p, busy }: { p: Provenance | null | undefined; busy?: boolean }) {
  const [tab, setTab] = useState<Tab>("inputs");
  if (!p) return null;
  const tabs = ([
    ["inputs", tr("Paramètres", "Inputs"), p.inputs.length],
    ["calc", tr("Calcul", "Calculation"), p.steps.length + p.greeks.length],
    ["methods", tr("Méthodes", "Methods"), p.methods.length],
    ["checks", tr("Contrôles", "Checks"), p.checks.length],
  ] as [Tab, string, number][]).filter((x) => x[2] > 0);
  const shown = tabs.some((x) => x[0] === tab) ? tab : tabs[0]?.[0];
  return (
    <Card title={tr("D'où viennent ces chiffres ?", "Where do these numbers come from?")} actions={
      <div className="card-controls"><Segmented value={shown} onChange={setTab} options={tabs.map(([value, label]) => ({ value, label }))} /></div>
    } flush>
      <div className={busy ? "busy" : ""}>
        {p.intro && <div className="card-body provenance-lead"><T x={p.intro} />{p.doc && <> <DocLink section={p.doc}>{tr(`Section ${p.doc} de la méthodologie →`, `Methodology section ${p.doc} →`)}</DocLink></>}</div>}
        {shown === "inputs" && (
          <>
            <div className="table-wrap">
              <table className="data provenance">
                <thead><tr><th>{tr("Paramètre", "Input")}</th><th>{tr("Valeur", "Value")}</th><th>{tr("Origine", "Source")}</th><th className="note">{tr("D'où il vient", "Where it comes from")}</th></tr></thead>
                <tbody>{p.inputs.map((x, i) => (
                  <tr key={i}><td className="strong"><T x={x.label} /></td><td className="strong">{fmt(x.value)}</td>
                    <td><span className={`badge source-${x.source}`}>{tr(...SOURCE[x.source])}</span></td><td className="note"><T x={x.detail} /></td></tr>
                ))}</tbody>
              </table>
            </div>
            <p className="muted chart-note provenance-foot">{tr(
              "Marché : lu tel quel dans la base. Estimé : calculé à partir de données de marché. Saisi : modifié à la main. Contrat : terme du produit. Modèle : calibré ou déduit par un modèle. Hypothèse : choix de la plateforme.",
              "Market: read as is from the database. Estimated: computed from market data. Typed: changed by hand. Contract: term of the product. Model: calibrated or derived by a model. Assumption: a platform choice.")}</p>
          </>
        )}
        {shown === "calc" && (
          <>
            {p.steps.length > 0 && <StepTable rows={p.steps} head={tr("Étape", "Step")} numbered />}
            {p.greeks.length > 0 && <StepTable rows={p.greeks} head={tr("Grecque", "Greek")} />}
            {p.notes && <p className="muted chart-note provenance-foot"><T x={p.notes} /></p>}
          </>
        )}
        {shown === "methods" && (
          <div className="provenance-methods">
            {p.methods.map((m, i) => (
              <section key={i}>
                <header><span className="strong"><T x={m.name} /></span>{m.value && <span className="strong num">{fmt(m.value)}</span>}</header>
                <dl>
                  <dt>{tr("Comment", "How")}</dt><dd><T x={m.how} /></dd>
                  <dt>{tr("Réglages", "Settings")}</dt><dd className="mono"><T x={m.settings} /></dd>
                  {m.greeks && <><dt>{tr("Grecques", "Greeks")}</dt><dd><T x={m.greeks} /></dd></>}
                  <dt>{tr("Pourquoi, et limites", "Why, and limits")}</dt><dd><T x={m.why} />{m.doc && <> <DocLink section={m.doc} /></>}</dd>
                </dl>
              </section>
            ))}
          </div>
        )}
        {shown === "checks" && (
          <div className="table-wrap">
            <table className="data provenance">
              <thead><tr><th>{tr("Contrôle", "Check")}</th><th className="note">{tr("Formule", "Formula")}</th><th>{tr("Valeurs", "Values")}</th><th>{tr("Résultat", "Result")}</th><th className="note">{tr("Ce que ça vérifie", "What it checks")}</th></tr></thead>
              <tbody>{p.checks.map((c, i) => (
                <tr key={i}><td className="strong"><T x={c.label} /></td><td className="note mono"><Formula text={c.formula} /></td><td><T x={c.values} /></td>
                  <td><span className={`badge ${c.ok ? "check-ok" : "check-ko"}`}>{c.ok ? "OK" : tr("À vérifier", "Look into it")}</span></td><td className="note"><T x={c.note} /></td></tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </div>
    </Card>
  );
}

function StepTable({ rows, head, numbered }: { rows: Provenance["steps"]; head: string; numbered?: boolean }) {
  return (
    <div className="table-wrap">
      <table className="data steps-table">
        <thead><tr><th>{head}</th><th style={{ textAlign: "left" }}>{tr("Formule", "Formula")}</th><th>{tr("Valeur", "Value")}</th></tr></thead>
        <tbody>{rows.map((s, i) => (
          <tr key={i} className={numbered && i === rows.length - 1 ? "result" : ""}>
            <td>{numbered && <span className="step-index">{i + 1}</span>}<T x={s.label} /></td>
            <td className="formula"><Formula text={s.formula} /></td>
            <td className="strong"><T x={s.value} /></td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}
