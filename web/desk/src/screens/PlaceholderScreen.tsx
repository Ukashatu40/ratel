import type { ReactNode } from "react";
import { PageHeader } from "../components/PageHeader";

// A page with nothing to show and the reason: the role does not include it, the API does not serve it yet, or no page
// has this address.
export default function PlaceholderScreen({ title, reason, children }: { title: string; reason?: string; children?: ReactNode }) {
  return (
    <div className="page">
      <PageHeader title={title} context={reason ?? "This screen is coming soon."} />
      {children}
    </div>
  );
}
