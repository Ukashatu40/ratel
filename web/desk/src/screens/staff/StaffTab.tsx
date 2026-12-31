import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ErrorNote, SkeletonRows } from "../../components/TableStates";
import { Badge } from "../../components/ui";
import { formatWAT, initials } from "../../lib/format";
import { useCan } from "../../lib/permissions";
import { ROLE_LABEL } from "../../lib/roles";
import { useCurrentUser } from "../../lib/useCurrentUser";
import { getStaff } from "./api";
import { SetupCodeDialog } from "./SetupCodeDialog";
import { EditStaffDrawer, NewStaffDrawer } from "./StaffDrawer";
import type { SetupCode, StaffMember } from "./types";

function Status({ member }: { member: StaffMember }) {
  if (!member.active) return <Badge tone="grey">Disabled</Badge>;
  if (member.lockedUntil !== null) return <Badge tone="red">Locked</Badge>;
  return member.setupPending ? <Badge tone="amber">Waiting for setup</Badge> : <Badge tone="green">Active</Badge>;
}

export function StaffTab() {
  const me = useCurrentUser();
  const canManage = useCan()("manage_staff");
  const { data, isPending, isError, refetch } = useQuery({ queryKey: ["staff"], queryFn: getStaff });
  const [open, setOpen] = useState<StaffMember | "new" | null>(null);
  const [issued, setIssued] = useState<SetupCode | null>(null);
  const showCode = (code: SetupCode) => { setOpen(null); setIssued(code); };
  const columns = canManage ? 6 : 5;
  return (
    <div className="stf-col">
      {canManage
        ? <div><button type="button" className="btn" onClick={() => setOpen("new")}>Add staff member</button></div>
        : <p className="muted">You can see who has access. Only a Super Admin can change it.</p>}
      <section className="card stf-card">
        {isError ? <ErrorNote onRetry={() => void refetch()}>The staff accounts could not be loaded.</ErrorNote> : (
          <div className="table-scroll"><table className="data-table">
            <thead><tr><th scope="col">Name</th><th scope="col">Email</th><th scope="col">Role</th><th scope="col">Account</th><th scope="col">Last sign-in (WAT)</th>{canManage && <th scope="col">Actions</th>}</tr></thead>
            <tbody>
              {isPending && <SkeletonRows columns={columns} />}
              {data?.map((s) => (
                <tr key={s.id}>
                  <td><div className="stf-name"><span className="avatar" aria-hidden="true">{initials(s.name)}</span>{s.name}{s.email === me.email && <Badge tone="blue">You</Badge>}</div></td>
                  <td>{s.email}</td>
                  <td>{ROLE_LABEL[s.role] ?? s.role}</td>
                  <td><Status member={s} /></td>
                  <td>{s.lastSignInAt ? formatWAT(s.lastSignInAt) : <span className="muted">Not recorded</span>}</td>
                  {canManage && <td><button type="button" className="btn btn--outline btn--sm" onClick={() => setOpen(s)} aria-label={`Manage ${s.name}`}>Manage</button></td>}
                </tr>
              ))}
            </tbody>
          </table></div>
        )}
      </section>
      {open === "new" && <NewStaffDrawer onIssued={showCode} onClose={() => setOpen(null)} />}
      {open && open !== "new" && <EditStaffDrawer key={open.id} member={open} isSelf={open.email === me.email} onIssued={showCode} onClose={() => setOpen(null)} />}
      {issued && <SetupCodeDialog issued={issued} onClose={() => setIssued(null)} />}
    </div>
  );
}
