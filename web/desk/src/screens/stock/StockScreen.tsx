import { useSearchParams } from "react-router";
import { PageHeader } from "../../components/PageHeader";
import { Tabs } from "../../components/Tabs";
import { stockTabOffered } from "../../lib/features";
import { NumbersTab } from "./NumbersTab";
import { SimsTab } from "./SimsTab";
import { StockHistoryTab } from "./StockHistoryTab";
import { VouchersTab } from "./VouchersTab";
import "./StockScreen.css";

const TABS = [{ key: "sims", label: "SIMs" }, { key: "numbers", label: "Numbers" }, { key: "vouchers", label: "Vouchers" }, { key: "history", label: "History" }] as const;
type TabKey = (typeof TABS)[number]["key"];

export default function StockScreen() {
  const [params, setParams] = useSearchParams();
  // Against the real API only the tabs it serves are shown (lib/features.ts); on mock data, all of them.
  const tabs = TABS.filter((t) => stockTabOffered(t.key));
  const first = tabs[0].key;
  const asked = params.get("tab");
  const tab: TabKey = tabs.find((t) => t.key === asked)?.key ?? first; // the open tab lives in the URL
  return (
    <div className="page">
      <PageHeader title="Stock & Vouchers" context={tabs.length > 1 ? "SIMs, numbers and top-up cards." : "Top-up cards: request, approve, print, stock and sell."} />
      <Tabs label="Kinds of stock" items={tabs} value={tab} onChange={(key) => setParams(key === first ? {} : { tab: key }, { replace: true })} />
      {tab === "sims" && <SimsTab />}
      {tab === "numbers" && <NumbersTab />}
      {tab === "vouchers" && <VouchersTab />}
      {tab === "history" && <StockHistoryTab />}
    </div>
  );
}
