import { Link } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { ErrorNote } from "../../components/TableStates";
import { Badge } from "../../components/ui";
import { formatMsisdn, formatNaira } from "../../lib/format";
import { getLineWallet } from "./api";

// One line's wallet above its ledger entries, with the check an auditor needs: the balance equals the sum of the entries.
export function LineWalletCard({ lineKey, onClear }: { lineKey: string; onClear: () => void }) {
  const { data, isPending, isError, refetch } = useQuery({ queryKey: ["wallet", "line", lineKey], queryFn: () => getLineWallet(lineKey) });
  if (isPending) return <div className="card skeleton" style={{ height: 96 }} aria-busy="true" />;
  if (isError) return <div className="card wal-line"><ErrorNote onRetry={() => void refetch()}>This wallet could not be loaded.</ErrorNote><button type="button" className="btn btn--outline btn--sm" onClick={onClear}>Show all lines</button></div>;
  const matches = data.balanceKobo === data.ledgerSumKobo; // a wallet's balance must always equal the sum of its ledger entries
  return (
    <section className="card wal-line" aria-label={`Wallet of ${formatMsisdn(data.msisdn)}`}>
      <div className="wal-line__who">
        <span className="muted">Wallet of</span>
        <b className="num">{formatMsisdn(data.msisdn)}</b>
        {data.customerName && <span className="muted">{data.customerName}</span>}
      </div>
      <div className="wal-line__who">
        <span className="muted">Balance</span>
        <b className="wal-line__amount num">{formatNaira(data.balanceKobo)}</b>
        {matches ? <Badge tone="green">Matches the ledger</Badge> : <Badge tone="red">Does not match the ledger</Badge>}
      </div>
      <div className="wal-line__actions">
        <Link className="btn btn--outline btn--sm" to={`/lines/${data.lineId}`}>View line</Link>
        <button type="button" className="btn btn--outline btn--sm" onClick={onClear}>Show all lines</button>
      </div>
      <p className="muted wal-line__note">Customers top up on RatelPay with a voucher or a card. Staff cannot add money from the Desk yet.</p>
    </section>
  );
}
