import { TriangleAlert } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { tr } from "../lib/i18n";

/** A page that cannot load its code (a chunk renamed by a deploy while the tab was open, a lost connection) or that
 *  throws while rendering. Without this, React unmounts the whole tree and the visitor sees a blank page. */
const isChunkError = (e: Error) =>
  /dynamically imported module|Importing a module script failed|Loading chunk|error loading dynamically/i.test(e.message);

class Boundary extends Component<{ resetKey: string; children: ReactNode }, { error: Error | null }> {
  state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Argus: page error", error, info.componentStack);
  }

  componentDidUpdate(prev: { resetKey: string }) {
    // another page: give it its chance
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const chunk = isChunkError(error);
    return (
      <div className="error-box" role="alert" style={{ marginTop: 8 }}>
        <TriangleAlert size={14} style={{ verticalAlign: -2, marginRight: 6 }} />
        {chunk
          ? tr("Cette page n'a pas pu être chargée : une nouvelle version du site a peut-être été publiée depuis l'ouverture de l'onglet, ou la connexion a été coupée.",
            "This page could not be loaded: a new version of the site may have been published since the tab was opened, or the connection dropped.")
          : tr("Cette page a rencontré une erreur :", "This page ran into an error:")}
        {!chunk && <> <code>{error.message}</code></>}
        <div style={{ marginTop: 10 }}>
          <button className="btn" onClick={() => window.location.reload()}>{tr("Recharger la page", "Reload the page")}</button>
        </div>
      </div>
    );
  }
}

/** Error boundary reset on every navigation. */
export function RouteErrorBoundary({ children }: { children: ReactNode }) {
  const { pathname } = useLocation();
  return <Boundary resetKey={pathname}>{children}</Boundary>;
}
