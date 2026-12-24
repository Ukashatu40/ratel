import { useState } from "react";
import { Dialog } from "../../components/Dialog";
import { formatWAT } from "../../lib/format";
import type { SetupCode } from "./types";

// The one time a setup code is seen. It lives in this dialog only: closing it forgets the code.
export function SetupCodeDialog({ issued, onClose }: { issued: SetupCode; onClose: () => void }) {
  const [copied, setCopied] = useState<"yes" | "failed" | null>(null);
  const { member, code, expiresAt } = issued;
  const page = `${window.location.origin}/set-password`;
  const copy = () => {
    if (code) void Promise.resolve().then(() => navigator.clipboard.writeText(code)).then(() => setCopied("yes"), () => setCopied("failed"));
  };
  if (!code) {
    return (
      <Dialog title="The account is saved, but its code cannot be shown" onClose={onClose}>
        <p>A code was already issued for this request and it is only shown once. Open {member.name}&apos;s account and choose <b>Reset password</b> to get a new one.</p>
        <div className="dialog__actions"><button type="button" className="btn" onClick={onClose}>Close</button></div>
      </Dialog>
    );
  }
  return (
    <Dialog title={`Setup code for ${member.name}`} wide onClose={onClose}>
      <p>Give this code to {member.name} privately. Whoever has it can take over the account.</p>
      <code className="stf-code" aria-label="Setup code">{code}</code>
      <div className="stf-copy">
        <button type="button" className="btn btn--outline btn--sm" onClick={copy}>Copy code</button>
        <span className="muted" role="status">{copied === "yes" ? "Copied" : copied === "failed" ? "Could not copy. Select the code and copy it." : ""}</span>
      </div>
      <ol className="stf-steps">
        <li>They open <b>{page}</b></li>
        <li>They enter <b>{member.email}</b> and the code</li>
        <li>They choose a password that only they know, then sign in</li>
      </ol>
      <div className="alert alert--warn">The code works once{expiresAt === null ? "" : `, until ${formatWAT(expiresAt)}`}. It will not be shown again after you close this.</div>
      <div className="dialog__actions"><button type="button" className="btn" onClick={onClose}>I have saved the code</button></div>
    </Dialog>
  );
}
