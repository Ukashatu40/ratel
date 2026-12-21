import { useSearchParams } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { EmptyState } from "../../components/EmptyState";
import { PageHeader } from "../../components/PageHeader";
import { ErrorNote, SkeletonRows } from "../../components/TableStates";
import { Tabs } from "../../components/Tabs";
import { Badge } from "../../components/ui";
import { formatGB, formatNaira } from "../../lib/format";
import { bundlesListed, getBundles, getPlans, offersEditable } from "./api";
import { bundleToForm, emptyForm, planToForm } from "./form";
import { OfferDrawer } from "./OfferDrawer";
import { VoiceTariffs } from "./VoiceTariffs";
import { SettingsCard } from "./SettingsCard";
import type { Kind, OfferStatus } from "./types";
import "./PlansScreen.css";
import { useCan } from "../../lib/permissions";

const StatusBadge = ({ status }: { status: OfferStatus }) => (status === "on_sale" ? <Badge tone="green">On sale</Badge> : <Badge tone="grey">Retired</Badge>);

// Two parts: what is sold, and the amounts for airtime, calls and texts (a long form that gets its own tab).
const TABS = [{ key: "offers", label: "Plans and bundles" }, { key: "settings", label: "Airtime and texts" }, { key: "voice", label: "Voice tariffs" }] as const;

// ?open=plan:p2 | bundle:b1 | new:plan | new:bundle  (the open drawer lives in the URL)
function parseOpen(v: string | null): { kind: Kind; id: string | null } | null {
  const [a, b] = (v ?? "").split(":");
  if (a === "new" && (b === "plan" || b === "bundle")) return { kind: b, id: null };
  if ((a === "plan" || a === "bundle") && b) return { kind: a, id: b };
  return null;
}

export default function PlansScreen() {
  const [params, setParams] = useSearchParams();
  const can = useCan();
  const editable = offersEditable() && can("manage_catalogue"); // only an admin changes the catalogue (ADR 0014); the API checks too
  const open = editable ? parseOpen(params.get("open")) : null;
  const plans = useQuery({ queryKey: ["plans"], queryFn: getPlans });
  const bundles = useQuery({ queryKey: ["bundles"], queryFn: getBundles });
  const tab = TABS.find((t) => t.key === params.get("tab"))?.key ?? "offers"; // the open tab lives in the URL
  const setOpen = (v: string | null) => setParams(v ? { open: v } : {}, { replace: true });

  // Work out what the drawer should show.
  let drawer: { kind: Kind; id: string | null; status: OfferStatus; initial: ReturnType<typeof emptyForm> } | null = null;
  if (open?.id === null) drawer = { kind: open.kind, id: null, status: "on_sale", initial: emptyForm() };
  else if (open?.kind === "plan") {
    const p = plans.data?.find((x) => x.planId === open.id);
    if (p) drawer = { kind: "plan", id: p.planId, status: p.status, initial: planToForm(p) };
  } else if (open?.kind === "bundle") {
    const b = bundles.data?.find((x) => x.bundleId === open.id);
    if (b) drawer = { kind: "bundle", id: b.bundleId, status: b.status, initial: bundleToForm(b) };
  }

  return (
    <div className={`page${drawer ? " plans--open" : ""}`}>
      <PageHeader title="Plans & Bundles" context="What Ratelplus sells today. Only an admin can change it; every change is kept in the audit trail.">
        {editable && tab === "offers" && <button type="button" className="btn btn--outline" onClick={() => setOpen("new:bundle")}>Create bundle</button>}
        {editable && tab === "offers" && <button type="button" className="btn" onClick={() => setOpen("new:plan")}>Create plan</button>}
      </PageHeader>

      <Tabs label="Parts of the catalogue" items={TABS} value={tab} onChange={(key) => setParams(key === "offers" ? {} : { tab: key }, { replace: true })} />

      {tab === "offers" && (
        <>
          <section className="card card--table" aria-busy={plans.isPending}>
            <h2 className="plans__h">Plans</h2>
            {plans.isError ? <ErrorNote onRetry={() => void plans.refetch()}>The plans could not be loaded.</ErrorNote> : (
              <div className="table-scroll"><table className="data-table">
                <thead><tr><th scope="col">Plan</th><th scope="col" className="right">Price</th><th scope="col">Validity</th><th scope="col" className="right">Data</th><th scope="col">Speed up/down</th><th scope="col">When data runs out</th><th scope="col">Status</th></tr></thead>
                <tbody>
                  {plans.isPending && <SkeletonRows columns={7} rows={3} />}
                  {plans.data?.map((p) => (
                    <tr key={p.planId} className={open?.id === p.planId ? "plans-row--on" : undefined}>
                      <td>{editable ? <button type="button" className="link" onClick={() => setOpen(`plan:${p.planId}`)}>{p.name}</button> : <b>{p.name}</b>}</td>
                      <td className="num right">{formatNaira(p.priceKobo)}</td><td className="num">{p.validityDays} {p.validityDays === 1 ? "day" : "days"}</td><td className="num right">{formatGB(p.dataBytes)}</td>
                      <td className="num">{p.speedUlMbps}/{p.speedDlMbps} Mbps</td><td>{p.onExhaustion === "slow" ? "Slow down" : "Stop internet"}</td>
                      <td><StatusBadge status={p.status} /></td>
                    </tr>
                  ))}
                  {plans.data?.length === 0 && <tr><td colSpan={7}><EmptyState title={editable ? "No plans yet." : "No plans on sale."}>{editable ? "Use Create plan to add the first one." : null}</EmptyState></td></tr>}
                </tbody>
              </table></div>
            )}
          </section>

          {bundlesListed() && (
            <section className="card card--table" aria-busy={bundles.isPending}>
              <h2 className="plans__h">Bundles <span className="muted plans__hint">extra data on top of a plan</span></h2>
              {bundles.isError ? <ErrorNote onRetry={() => void bundles.refetch()}>The bundles could not be loaded.</ErrorNote> : (
                <div className="table-scroll"><table className="data-table">
                  <thead><tr><th scope="col">Bundle</th><th scope="col" className="right">Price</th><th scope="col">Validity</th><th scope="col" className="right">Data</th><th scope="col" className="right">Per GB</th><th scope="col">Status</th></tr></thead>
                  <tbody>
                    {bundles.isPending && <SkeletonRows columns={6} rows={3} />}
                    {bundles.data?.map((b) => (
                      <tr key={b.bundleId} className={open?.id === b.bundleId ? "plans-row--on" : undefined}>
                        <td>{editable ? <button type="button" className="link" onClick={() => setOpen(`bundle:${b.bundleId}`)}>{b.name}</button> : <b>{b.name}</b>}</td>
                        <td className="num right">{formatNaira(b.priceKobo)}</td><td className="num">{b.validityDays} {b.validityDays === 1 ? "day" : "days"}</td><td className="num right">{formatGB(b.dataBytes)}</td><td className="num right">{formatNaira(Math.round(b.priceKobo / (b.dataBytes / 1e9)))}</td><td><StatusBadge status={b.status} /></td>
                      </tr>
                    ))}
                    {bundles.data?.length === 0 && <tr><td colSpan={6}><EmptyState title="No bundles yet.">{editable ? "Use Create bundle to add the first one." : null}</EmptyState></td></tr>}
                  </tbody>
                </table></div>
              )}
            </section>
          )}
        </>
      )}

      {tab === "settings" && <SettingsCard editable={editable} />}
      {tab === "voice" && <VoiceTariffs editable={editable} />}

      {drawer && <OfferDrawer key={params.get("open")} kind={drawer.kind} id={drawer.id} status={drawer.status} initial={drawer.initial} onClose={() => setOpen(null)} />}
    </div>
  );
}
