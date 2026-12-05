import { Link, useLocation } from "react-router-dom";
import { tr } from "../lib/i18n";

/** Any path that is not a route of the app: say so, rather than showing the overview as if the link had worked. */
export default function NotFound() {
  const { pathname } = useLocation();
  return (
    <>
      <div className="page-head">
        <div>
          <h1 className="page-title">{tr("Page introuvable", "Page not found")}</h1>
          <div className="page-sub">
            {tr("Aucune page d'Argus ne correspond à ", "No Argus page matches ")}<code>{pathname}</code>.
          </div>
        </div>
      </div>
      <p>
        <Link to="/">{tr("Vue d'ensemble", "Overview")}</Link>
        {" · "}
        <Link to="/about">{tr("Présentation d'Argus", "About Argus")}</Link>
      </p>
    </>
  );
}
