import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Breadcrumbs } from "../../components/Breadcrumbs";
import { Menu, MenuItem, MenuLink } from "../../components/Menu";
import { PageHeader } from "../../components/PageHeader";
import { Tabs } from "../../components/Tabs";
import { DataStatus, SimStatus } from "../../components/LineStatus";
import { ApiError } from "../../lib/api";
import { formatMsisdn } from "../../lib/format";
import { useCan } from "../../lib/permissions";
import { HIDDEN_CUSTOMER, NEXT_ATTACH_NOTE } from "../../lib/messages";
import { CareDialog } from "../lines/CareDialog";
import type { CareKind } from "../lines/types";
import { getLine } from "./api";
import { BuyOfferDialog } from "./BuyOfferDialog";
import { CallsTab } from "./CallsTab";
import { ContinueSale } from "./ContinueSale";
import { GrantDataDialog } from "./GrantDataDialog";
import { HistoryTab } from "./HistoryTab";
import { OverviewTab } from "./OverviewTab";
import { RenewalControl } from "./RenewalControl";
import { ReceiptsTab } from "./ReceiptsTab";
import { UsageTab } from "./UsageTab";
import "./LineDetailScreen.css";

const TABS = [{ key: "overview", label: "Overview" }, { key: "usage", label: "Usage" }, { key: "calls", label: "Calls" }, { key: "receipts", label: "Recharges & bundles" }, { key: "history", label: "History" }] as const;
type TabKey = (typeof TABS)[number]["key"];
const isTab = (v: string | null): v is TabKey => TABS.some((t) => t.key === v);

export default function LineDetailScreen() {
  const { lineId = "" } = useParams(); // the line's id in the API
  const can = useCan();
  const [params, setParams] = useSearchParams();
  // Who called whom needs read_customers, as the API asks (ADR 0014): without it there is no Calls tab.
  const tabs = TABS.filter((t) => (t.key !== "calls" || can("read_customers")) && (t.key !== "receipts" || can("read_finance")));
  const wanted = params.get("tab");
  const tab: TabKey = isTab(wanted) && tabs.some((t) => t.key === wanted) ? wanted : "overview"; // the open tab lives in the URL
  const [acting, setActing] = useState<CareKind | null>(null);
  const [grantLine, setGrantLine] = useState<string | null>(null);
  const [buying, setBuying] = useState<"plan" | "bundle" | null>(null);
  const queryClient = useQueryClient();

  const { data: line, isPending, isError, error, refetch } = useQuery({
    queryKey: ["line", lineId],
    queryFn: () => getLine(lineId),
    retry: (count, e) => !(e instanceof ApiError && e.status === 404) && count < 1, // do not retry "not found"
  });

  if (isPending) return <div className="card skeleton" style={{ height: 160 }} aria-busy="true" />;
  if (isError) {
    const notFound = error instanceof ApiError && error.status === 404;
    return (
      <div className="card ld-message">
        <b>{notFound ? "That line does not exist." : "The line could not be loaded."}</b>
        {!notFound && <button type="button" className="btn btn--sm" onClick={() => refetch()}>Try again</button>}
        <Link to="/lines" className="btn btn--outline btn--sm">Back to lines</Link>
      </div>
    );
  }

  // From the line state machine: suspend from active or out_of_data, reinstate from suspended, terminate from any state
  // but terminated. Who may: suspend_line and terminate_line (an admin's only), ADR 0014. A line in service, out of data
  // or expired may buy (the API refuses a suspended or terminated one); one still awaiting activation finishes its sale.
  const canSuspend = can("suspend_line") && (line.state === "active" || line.state === "out_of_data");
  const canReinstate = can("suspend_line") && line.state === "suspended";
  const canTerminate = can("terminate_line") && line.state !== "terminated";
  const inService = line.state === "active" || line.state === "out_of_data" || line.state === "expired";
  const canBuy = can("sell_offer") && inService;
  const canGrant = can("grant_data") && inService;
  const hasMore = canSuspend || canReinstate || canTerminate || can("read_finance");
  const setTab = (t: TabKey) => setParams(t === "overview" ? {} : { tab: t }, { replace: true });
  const number = formatMsisdn(line.msisdn);

  return (
    <div className="page ld-page">
      <PageHeader
        crumbs={<Breadcrumbs items={[{ label: "Lines", to: "/lines" }, { label: number }]} />}
        tabTitle="Line"
        title={<><span className="num">{number}</span> <span className="ld-status"><span>SIM status <SimStatus state={line.state} /></span><span>Data plan <DataStatus state={line.state} pending={line.allowanceTotalBytes ? 0 : line.pendingWelcomeBytes} /></span></span></>}
        context={<span className="ld-context">
          {can("read_customers") ? <Link className="ld-customer" to={`/customers?customer=${line.customerId}`}>{line.customerName}</Link> : <span>{HIDDEN_CUSTOMER}</span>}
          <span>{line.planName}</span>
          <span className="num">IMSI {line.imsi}</span>
          <span className="num">ICCID {line.iccid}</span>
        </span>}
      >
        {canBuy && <button type="button" className="btn" onClick={() => setBuying("plan")}>Renew or change plan</button>}
        {canBuy && <button type="button" className="btn btn--outline" onClick={() => setBuying("bundle")}>Buy bundle</button>}
        {canGrant && <button type="button" className="btn btn--outline" onClick={() => setGrantLine(lineId)}>Grant complimentary data</button>}
        {hasMore && (
          <Menu label={`More actions for ${number}`} trigger={<>More <span aria-hidden="true">▾</span></>} triggerClassName="btn btn--outline">
            {can("read_finance") && <MenuLink to={`/finance/wallet?line=${line.lineId}`}>View airtime and ledger</MenuLink>}
            {canReinstate && <MenuItem onSelect={() => setActing("reinstate")}>Reinstate line</MenuItem>}
            {can("suspend_line") && !canReinstate && line.state !== "terminated" && <MenuItem danger disabled={!canSuspend} onSelect={() => setActing("suspend")}>Suspend line</MenuItem>}
            {canTerminate && <MenuItem danger onSelect={() => setActing("terminate")}>Terminate line</MenuItem>}
          </Menu>
        )}
      </PageHeader>

      {can("suspend_line") && line.state !== "terminated" && <div className="alert alert--warn">{NEXT_ATTACH_NOTE}</div>}

      <Tabs label="Parts of this line" items={tabs} value={tab} onChange={setTab} />

      {line.state === "awaiting_activation" && can("activate_line") && <ContinueSale line={line} />}

      {tab === "overview" && line.state !== "terminated" && line.state !== "awaiting_activation" && (
        <RenewalControl key={lineId} lineId={lineId} canEdit={can("sell_offer")} />
      )}
      {tab === "overview" && <OverviewTab line={line} lineKey={lineId} />}
      {tab === "usage" && <UsageTab lineKey={lineId} />}
      {tab === "calls" && <CallsTab lineKey={lineId} msisdn={line.msisdn} />}
      {tab === "receipts" && <ReceiptsTab key={lineId} lineKey={lineId} lineId={line.lineId} />}
      {tab === "history" && <HistoryTab lineKey={lineId} />}

      {canGrant && grantLine === lineId && <GrantDataDialog key={lineId} line={line} lineKey={lineId} onClose={() => setGrantLine(null)} />}
      {buying && <BuyOfferDialog key={buying} kind={buying} line={line} onClose={() => setBuying(null)} />}
      {acting && (
        <CareDialog kind={acting} line={line} onClose={() => { setActing(null); void queryClient.invalidateQueries({ queryKey: ["line", lineId] }); }} />
      )}
    </div>
  );
}