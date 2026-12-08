import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Link } from "react-router";

interface Props {
  label: string; // the accessible name of the button: say what the menu is for, and for which record
  trigger: ReactNode;
  triggerClassName?: string;
  placement?: "below-end" | "below-start" | "above-start";
  children: ReactNode; // MenuItem and MenuLink elements, and at most one MenuNote
}

const GAP = 4; // between the button and its list
const EDGE = 8; // the list never touches the edge of the window

// A button that opens a short list of actions. It closes after a choice, on Escape (focus goes back to the button), on
// a click outside and when the page scrolls. Up and Down move through the items; Home and End jump to the ends.
// The list is placed against the window, not the page, so a table that scrolls sideways cannot cut it off; it opens
// upwards when there is no room below.
export function Menu({ label, trigger, triggerClassName, placement = "below-end", children }: Props) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const id = useId();
  const items = () => Array.from(list.current?.querySelectorAll<HTMLElement>('[role="menuitem"]:not(:disabled)') ?? []);

  useLayoutEffect(() => {
    if (!open || !button.current || !list.current) return;
    const b = button.current.getBoundingClientRect();
    const l = list.current.getBoundingClientRect();
    const fitsBelow = b.bottom + GAP + l.height + EDGE <= window.innerHeight;
    const fitsAbove = b.top - GAP - l.height >= EDGE;
    const above = placement.startsWith("above") ? fitsAbove || !fitsBelow : !fitsBelow && fitsAbove;
    const left = placement.endsWith("end") ? b.right - l.width : b.left;
    list.current.style.top = `${above ? Math.max(EDGE, b.top - GAP - l.height) : b.bottom + GAP}px`;
    list.current.style.left = `${Math.max(EDGE, Math.min(left, window.innerWidth - l.width - EDGE))}px`;
  }, [open, placement]);

  useEffect(() => {
    if (!open) return;
    items()[0]?.focus();
    const close = () => setOpen(false);
    const outside = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) close(); };
    document.addEventListener("mousedown", outside);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("mousedown", outside);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  const onKeyDown = (e: KeyboardEvent) => {
    if (!open) return;
    if (e.key === "Escape") { e.stopPropagation(); setOpen(false); button.current?.focus(); return; }
    if (e.key === "Tab") { setOpen(false); return; }
    const all = items();
    const at = all.indexOf(document.activeElement as HTMLElement);
    const to = e.key === "ArrowDown" ? (at + 1) % all.length : e.key === "ArrowUp" ? (at - 1 + all.length) % all.length : e.key === "Home" ? 0 : e.key === "End" ? all.length - 1 : -1;
    if (to >= 0) { e.preventDefault(); all[to]?.focus(); }
  };

  return (
    <div className="menu" ref={box} onKeyDown={onKeyDown}>
      <button ref={button} type="button" className={triggerClassName} aria-haspopup="menu" aria-expanded={open} aria-controls={open ? id : undefined} aria-label={label} onClick={() => setOpen(!open)}>
        {trigger}
      </button>
      {open && <div ref={list} id={id} role="menu" aria-label={label} className="menu__list" onClick={() => setOpen(false)}>{children}</div>}
    </div>
  );
}

const itemClass = (danger?: boolean) => `menu__item${danger ? " menu__item--danger" : ""}`;

export const MenuItem = ({ onSelect, danger, disabled, children }: { onSelect: () => void; danger?: boolean; disabled?: boolean; children: ReactNode }) => (
  <button type="button" role="menuitem" className={itemClass(danger)} disabled={disabled} onClick={onSelect}>{children}</button>
);

// A choice that opens another page.
export const MenuLink = ({ to, children }: { to: string; children: ReactNode }) => <Link role="menuitem" className={itemClass()} to={to}>{children}</Link>;

// Words in a menu that are not an action (who is signed in, what a choice leads to). A click on them does not close it.
export const MenuNote = ({ foot, children }: { foot?: boolean; children: ReactNode }) => (
  <div className={`menu__note${foot ? " menu__note--foot" : ""}`} onClick={(e) => e.stopPropagation()}>{children}</div>
);
