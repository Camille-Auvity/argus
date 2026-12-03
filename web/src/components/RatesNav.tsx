import { NavLink } from "react-router-dom";
import { tr } from "../lib/i18n";

const PAGES = [
  { to: "/rates", label: ["Courbes & obligations", "Curves & bonds"] },
  { to: "/rates/fra", label: ["FRA", "FRA"] },
  { to: "/rates/calendriers", label: ["Calendriers & échéanciers", "Calendars & schedules"] },
  { to: "/rates/rfr", label: ["€STR, SOFR et OIS", "€STR, SOFR and OIS"] },
] as const;

/** Tabs shared by the rate pages. */
export function RatesNav() {
  return (
    <nav className="tabs subnav" aria-label={tr("Taux", "Rates")}>
      {PAGES.map((p) => <NavLink key={p.to} to={p.to} end className={({ isActive }) => (isActive ? "on" : "")}>{tr(p.label[0], p.label[1])}</NavLink>)}
    </nav>
  );
}
