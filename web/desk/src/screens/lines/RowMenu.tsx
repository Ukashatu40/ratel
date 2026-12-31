import { Menu, MenuItem, MenuLink, MenuNote } from "../../components/Menu";
import { formatMsisdn } from "../../lib/format";
import { NEXT_ATTACH_NOTE } from "../../lib/messages";
import { useCan } from "../../lib/permissions";
import type { CareKind, LineRow } from "./types";

// A row's actions: view the line, and suspend or reinstate it. (Terminate is on the line page.) The button is named
// after its line, so a screen reader or voice control can tell one row's button from the next.
// Staff top-up is not here: the Desk has no such operation yet (docs/desk-ux-specification.md, "Recharge").
export function RowMenu({ line, onAct }: { line: LineRow; onAct: (kind: CareKind, line: LineRow) => void }) {
  const can = useCan(); // suspending needs suspend_line (ADR 0014)
  // Only active and out-of-data lines can be suspended, and only a suspended one reinstated (the line state machine).
  const canSuspend = line.state === "active" || line.state === "out_of_data";
  const canReinstate = line.state === "suspended";
  return (
    <Menu label={`Actions for ${formatMsisdn(line.msisdn)}`} trigger={<>Actions <span aria-hidden="true">▾</span></>} triggerClassName="btn btn--outline btn--sm">
      <MenuLink to={`/lines/${line.lineId}`}>View details</MenuLink>
      {can("suspend_line") && (canReinstate
        ? <MenuItem onSelect={() => onAct("reinstate", line)}>Reinstate</MenuItem>
        : <MenuItem danger disabled={!canSuspend} onSelect={() => onAct("suspend", line)}>Suspend</MenuItem>)}
      {can("suspend_line") && <MenuNote foot>{NEXT_ATTACH_NOTE}</MenuNote>}
    </Menu>
  );
}
