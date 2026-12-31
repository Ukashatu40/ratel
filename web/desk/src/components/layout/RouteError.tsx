import { useEffect } from "react";
import { Link, useRouteError } from "react-router";
import { PageHeader } from "../PageHeader";

// Shown in place of a page that failed while it was being drawn, so one fault does not blank the whole Desk or show the
// router's own error screen. The details go to the browser console for whoever investigates; the page shows none of
// them (a stack trace or an API body is not for the screen).
export function RouteError({ bare = false }: { bare?: boolean }) {
  const error = useRouteError();
  useEffect(() => { console.error(error); }, [error]);
  return (
    <div className="page" role="alert" style={bare ? { padding: 24 } : undefined}>
      <PageHeader title="This page could not be shown" context="Something went wrong while showing it. Reload the page. If it happens again, tell an admin which page it was." />
      <p style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <button type="button" className="btn" onClick={() => window.location.reload()}>Reload the page</button>
        <Link className="btn btn--outline" to="/">Go to the first page</Link>
      </p>
    </div>
  );
}
