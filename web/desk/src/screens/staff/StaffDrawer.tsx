import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Drawer } from "../../components/Drawer";
import { useToast } from "../../components/toastContext";
import { ApiError } from "../../lib/api";
import { ROLE_CODES, ROLE_HINT, ROLE_LABEL, type RoleCode } from "../../lib/roles";
import { createStaff, resetPassword, setAccess } from "./api";
import { OwnPasswordField, TextField } from "./Fields";
import type { SetupCode, StaffMember } from "./types";
import { useRequestKey } from "./useRequestKey";

type Errors = Partial<Record<"name" | "email" | "reason" | "password", string>>;
const isWrongPassword = (e: unknown) => e instanceof ApiError && e.code === "wrong_password";
const reasonError = (reason: string) => (reason.trim().length < 3 ? "Say why, in a few words" : undefined);
const passwordError = (password: string) => (password ? undefined : "Enter your own password");
const found = (errors: Errors) => Object.values(errors).some(Boolean);

function useSaved() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: ["staff"] });
    void queryClient.invalidateQueries({ queryKey: ["audit"] });
  };
}

const RoleField = ({ role, onChange }: { role: RoleCode; onChange: (role: RoleCode) => void }) => (
  <div className="field">
    <label htmlFor="s-role">Role</label>
    <select id="s-role" className="input" value={role} aria-describedby="s-role-hint" onChange={(e) => onChange(e.target.value as RoleCode)}>
      {ROLE_CODES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
    </select>
    <span className="field__hint" id="s-role-hint">{ROLE_HINT[role]}</span>
  </div>
);
const Failure = ({ error }: { error: Error | null }) =>
  error && !isWrongPassword(error) ? <div className="alert alert--danger stf-gap" role="alert">{error instanceof ApiError ? error.message : "Could not reach the server. Try again: it will not be done twice."}</div> : null;

export function NewStaffDrawer({ onIssued, onClose }: { onIssued: (issued: SetupCode) => void; onClose: () => void }) {
  const saved = useSaved(), keyFor = useRequestKey();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<RoleCode>("agent");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const input = { name: name.trim(), email: email.trim(), role };
  const save = useMutation({
    mutationFn: () => createStaff(input, password, keyFor(input)),
    onSuccess: (issued) => { saved(); onIssued(issued); },
    onError: (e) => { if (isWrongPassword(e)) { setPassword(""); setErrors({ password: e.message }); } },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const next: Errors = {
      name: input.name ? undefined : "Enter their full name",
      email: /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(input.email) ? undefined : "Enter a valid email address",
      password: passwordError(password),
    };
    setErrors(next);
    if (!found(next)) save.mutate();
  };
  return (
    <Drawer label="New staff account" title="Add a staff member" onClose={onClose}>
      <form onSubmit={submit} noValidate>
        <TextField id="s-name" label="Full name" autoComplete="off" maxLength={120} value={name} onChange={setName} error={errors.name} />
        <TextField id="s-email" label="Email (their sign-in name)" type="email" autoComplete="off" maxLength={120} value={email} onChange={setEmail} error={errors.email} hint="It cannot be changed later." />
        <RoleField role={role} onChange={setRole} />
        <OwnPasswordField id="s-password" value={password} onChange={setPassword} error={errors.password} />
        <Failure error={save.error} />
        <p className="muted stf-gap">You will get a one-time setup code to give them. They choose their own password with it.</p>
        <div className="stf-actions">
          <button type="button" className="btn btn--outline" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn" disabled={save.isPending}>{save.isPending ? "Adding..." : "Add staff member"}</button>
        </div>
      </form>
    </Drawer>
  );
}

export function EditStaffDrawer({ member, isSelf, onIssued, onClose }: { member: StaffMember; isSelf: boolean; onIssued: (issued: SetupCode) => void; onClose: () => void }) {
  const saved = useSaved(), keyFor = useRequestKey(), toast = useToast();
  const [role, setRole] = useState(member.role);
  const [active, setActive] = useState(member.active);
  const [reason, setReason] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const change = { ...(role === member.role ? {} : { role }), ...(active === member.active ? {} : { active }), reason: reason.trim() };
  const changed = role !== member.role || active !== member.active;
  const refused = (e: Error) => { if (isWrongPassword(e)) { setPassword(""); setErrors({ password: e.message }); } };

  const save = useMutation({
    mutationFn: () => setAccess(member.id, change, password, keyFor(change)),
    onSuccess: () => { saved(); toast(`${member.name}'s account was changed`); onClose(); },
    onError: refused,
  });
  const reset = useMutation({
    mutationFn: () => resetPassword(member.id, reason, password, keyFor({ reset: reason.trim() })),
    onSuccess: (issued) => { saved(); onIssued(issued); },
    onError: refused,
  });
  const busy = save.isPending || reset.isPending;
  const run = (action: { mutate: () => void }) => {
    const next: Errors = { reason: reasonError(reason), password: passwordError(password) };
    setErrors(next);
    save.reset();
    reset.reset();
    if (!found(next)) action.mutate();
  };

  return (
    <Drawer label={`Staff account: ${member.name}`} title={member.name} onClose={onClose}>
      <p className="muted stf-gap">{member.email}</p>
      {isSelf ? <div className="alert alert--warn">This is your own account. Another admin has to change it or reset its password.</div> : (
        <form onSubmit={(e) => { e.preventDefault(); if (changed) run(save); }} noValidate>
          <RoleField role={role} onChange={setRole} />
          <div className="field">
            <label htmlFor="s-status">Account</label>
            <select id="s-status" className="input" value={active ? "active" : "disabled"} onChange={(e) => setActive(e.target.value === "active")}>
              <option value="active">Active</option><option value="disabled">Disabled (cannot sign in)</option>
            </select>
          </div>
          <TextField id="s-reason" label="Reason (kept in the audit log)" maxLength={200} value={reason} onChange={setReason} error={errors.reason} hint="Never type a password or a setup code here." />
          <OwnPasswordField id="s-password" value={password} onChange={setPassword} error={errors.password} />
          <Failure error={save.error ?? reset.error} />
          {changed && <p className="muted stf-gap">{member.name} will be signed out at once.</p>}
          <div className="stf-actions">
            <button type="button" className="btn btn--outline" onClick={onClose}>Cancel</button>
            <button type="submit" className="btn" disabled={busy || !changed}>{save.isPending ? "Saving..." : "Save changes"}</button>
          </div>
          {member.active && (
            <section className="stf-reset">
              <h3>Reset password</h3>
              <p className="muted">For a forgotten password or a lost setup code. Their old password stops working, they are signed out, and you get a new code to give them. Uses the reason and password above.</p>
              <button type="button" className="btn btn--danger" disabled={busy || changed} onClick={() => run(reset)}>{reset.isPending ? "Resetting..." : "Reset password"}</button>
            </section>
          )}
        </form>
      )}
    </Drawer>
  );
}
