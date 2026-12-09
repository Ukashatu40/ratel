import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router";
import { formatClock, initials } from "../../lib/format";
import { screenOffered } from "../../lib/features";
import { useCurrentUser } from "../../lib/useCurrentUser";
import { useAuth } from "../../lib/authContext";
import { useCan } from "../../lib/permissions";
import { useMedia } from "../../lib/useMedia";
import { Menu, MenuItem, MenuNote } from "../Menu";
import { Icon } from "../ui";
import { NAV, NAV_GROUPS } from "./nav";
import "./layout.css";

const RAIL_KEY = "ratel.desk.rail"; // "collapsed" or absent; a choice per browser, nothing personal
const readCollapsed = (): boolean => { try { return localStorage.getItem(RAIL_KEY) === "collapsed"; } catch { return false; } };
const typingIn = (el: EventTarget | null): boolean => el instanceof HTMLElement && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));

// The name and role open a menu; signing out is a choice in it, never the click on the name itself.
function AccountMenu() {
  const user = useCurrentUser();
  const { signOut } = useAuth();
  return (
    <Menu label={`Account: ${user.name}`} placement="above-start" triggerClassName="rail__account" trigger={
      <><span className="rail__avatar" aria-hidden="true">{initials(user.name)}</span><span className="rail__who"><b>{user.name}</b><span>{user.role}</span></span></>
    }>
      <MenuNote><b>{user.name}</b>{user.email && <span className="rail__email">{user.email}</span>}<span>{user.role}</span></MenuNote>
      <MenuItem onSelect={() => void signOut()}><Icon name="signOut" size={16} />Sign out</MenuItem>
    </Menu>
  );
}

function TopBar({ onOpenMenu }: { onOpenMenu: () => void }) {
  const navigate = useNavigate();
  const can = useCan();
  const [query, setQuery] = useState("");
  const [now, setNow] = useState(() => new Date());
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 30_000);
    return () => clearInterval(id);
  }, []);
  // "/" puts the cursor in the search box, unless the person is already typing somewhere.
  useEffect(() => {
    const slash = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey || typingIn(e.target) || document.querySelector("dialog[open]")) return;
      if (!box.current) return;
      e.preventDefault();
      box.current.focus();
    };
    document.addEventListener("keydown", slash);
    return () => document.removeEventListener("keydown", slash);
  }, []);
  const search = (e: FormEvent) => {
    e.preventDefault();
    const q = query.trim();
    if (q) navigate(`/lines?q=${encodeURIComponent(q)}`);
  };
  return (
    <header className="topbar">
      <button type="button" className="topbar__menu" aria-label="Open the menu" onClick={onOpenMenu}><Icon name="menu" size={20} /></button>
      {can("read_lines") ? (
        <form className="topbar__search" role="search" onSubmit={search}>
          <Icon name="search" size={16} />
          <input ref={box} type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search phone number, ICCID or IMSI" aria-label="Search lines" aria-keyshortcuts="/" />
          <kbd aria-hidden="true">/</kbd>
        </form>
      ) : <span className="topbar__search" />}
      <span className="topbar__clock num">WAT {formatClock(now)}</span>
    </header>
  );
}

export function AppShell() {
  const can = useCan();
  const [chosen, setChosen] = useState(readCollapsed);
  const [openOnPhone, setOpenOnPhone] = useState(false);
  const phone = useMedia("(max-width: 767px)"); // the menu is a panel over the page
  const tablet = useMedia("(min-width: 768px) and (max-width: 1023px)"); // icons only, to leave the page its width
  const collapsed = !phone && (chosen || tablet);
  const rail = useRef<HTMLElement>(null);
  const entries = NAV.filter((n) => screenOffered(n.to) && can(n.needs));

  const toggle = () => {
    const next = !chosen;
    setChosen(next);
    try { if (next) localStorage.setItem(RAIL_KEY, "collapsed"); else localStorage.removeItem(RAIL_KEY); } catch { /* private mode: the choice lasts for this page */ }
  };
  // On a phone the menu is a panel over the page: it closes after a choice, on Escape and on a tap outside.
  useEffect(() => {
    if (!openOnPhone) return;
    rail.current?.querySelector<HTMLElement>("nav a")?.focus();
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpenOnPhone(false); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [openOnPhone]);

  return (
    <div className={`shell${collapsed ? " shell--collapsed" : ""}${openOnPhone ? " shell--menu-open" : ""}`}>
      <aside className="rail" ref={rail}>
        <div className="rail__stripe" />
        <div className="rail__top">
          <Link to="/" className="rail__logo" onClick={() => setOpenOnPhone(false)}><img src="/ratel_logo.png" alt="Ratel: power to connect" width="383" height="134" /></Link>
          <button type="button" className="rail__toggle" aria-label={collapsed ? "Show the menu's labels" : "Show the menu as icons only"} aria-pressed={collapsed} onClick={toggle}><Icon name="collapse" /></button>
        </div>
        <nav className="rail__nav" aria-label="Main" onClick={() => setOpenOnPhone(false)}>
          {NAV_GROUPS.map((group) => {
            const inGroup = entries.filter((n) => n.group === group);
            if (inGroup.length === 0) return null;
            return (
              <div key={group} className="rail__group" role="group" aria-label={group}>
                <p className="rail__heading" aria-hidden="true">{group}</p>
                {inGroup.map((n) => (
                  <NavLink key={n.to} to={n.to} end={n.to === "/"} data-tip={n.label} className={({ isActive }) => `rail__link${isActive ? " rail__link--active" : ""}`}>
                    <Icon name={n.icon} /><span>{n.label}</span>
                  </NavLink>
                ))}
              </div>
            );
          })}
        </nav>
        <AccountMenu />
      </aside>
      {openOnPhone && <button type="button" className="shell__scrim" aria-label="Close the menu" onClick={() => setOpenOnPhone(false)} />}
      <div className="shell__col">
        <TopBar onOpenMenu={() => setOpenOnPhone(true)} />
        <main className="shell__main"><Outlet /></main>
      </div>
    </div>
  );
}
