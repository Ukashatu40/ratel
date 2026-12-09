import { Link } from "react-router";

// Where a page sits under a list: "Lines / 0700 000 0100". The last item is the page itself and is not a link.
export function Breadcrumbs({ items }: { items: { label: string; to?: string }[] }) {
  return (
    <nav className="crumbs" aria-label="Breadcrumb">
      <ol>
        {items.map((item, i) => (
          <li key={item.label} aria-current={i === items.length - 1 ? "page" : undefined}>
            {item.to ? <Link to={item.to}>{item.label}</Link> : item.label}
          </li>
        ))}
      </ol>
    </nav>
  );
}
