import type { ReactNode } from "react";

// The top of every page, in the same order: where it sits (a breadcrumb, if any), its title with one line of context,
// and the page's single primary action on the right.
// `tabTitle` names the browser tab when the title is not plain text. It never holds a customer's name or number: tab
// titles end up in the browser's history.
export function PageHeader({ title, tabTitle, context, crumbs, children }: { title: ReactNode; tabTitle?: string; context?: ReactNode; crumbs?: ReactNode; children?: ReactNode }) {
  const tab = tabTitle ?? (typeof title === "string" ? title : null);
  return (
    <header className="page-head">
      {tab && <title>{`${tab} | RatelDesk`}</title>}
      {crumbs}
      <div className="page-head__row">
        <div className="page-head__text">
          <h1>{title}</h1>
          {context && <p className="muted">{context}</p>}
        </div>
        {children && <div className="page-head__actions">{children}</div>}
      </div>
    </header>
  );
}
