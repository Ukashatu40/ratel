import type { ReactNode } from "react";
import { Link } from "react-router";

// One number that matters, with its name and one line saying what it counts or since when. With `to`, the name leads
// to the list behind the number.
export const KeyFigure = ({ label, value, context, to }: { label: string; value: ReactNode; context?: ReactNode; to?: string }) => (
  <div className="figure">
    <span className="figure__label">{to ? <Link to={to}>{label}</Link> : label}</span>
    <span className="figure__value num">{value}</span>
    {context && <span className="figure__context muted">{context}</span>}
  </div>
);
