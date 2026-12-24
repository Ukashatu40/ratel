import { useSearchParams } from "react-router";
import { PageHeader } from "../../components/PageHeader";
import { Tabs } from "../../components/Tabs";
import { AuditTab } from "./AuditTab";
import { StaffTab } from "./StaffTab";
import "./StaffScreen.css";

const TABS = [{ key: "staff", label: "Staff accounts" }, { key: "audit", label: "Audit log" }] as const;

export default function StaffScreen() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") === "audit" ? "audit" : "staff"; // the open tab lives in the URL
  return (
    <div className="page">
      <PageHeader title="Staff & Audit" context="Who can use RatelDesk, and who changed what." />
      <Tabs label="Staff and audit" items={TABS} value={tab} onChange={(key) => setParams(key === "audit" ? { tab: key } : {}, { replace: true })} />
      {tab === "staff" ? <StaffTab /> : <AuditTab />}
    </div>
  );
}
