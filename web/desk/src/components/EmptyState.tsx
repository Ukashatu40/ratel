import type { ReactNode } from "react";

// Nothing to show: say why in `title`, and what to do about it in the children (a sentence, a button or a link).
export const EmptyState = ({ title, children }: { title: string; children?: ReactNode }) => (
  <div className="empty"><b>{title}</b>{children}</div>
);
