import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { ApiError } from "../lib/api";
import { setPassword } from "./staff/api";
import { TextField } from "./staff/Fields";
import "./SetPasswordScreen.css";

const MIN = 12;

// A new staff member, or one whose password was reset, chooses a password with the setup code an admin gave them. Open
// without signing in. The code is typed here and never read from the address, which browsers and proxies keep.
export default function SetPasswordScreen() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [password, setPasswordText] = useState("");
  const [again, setAgain] = useState("");
  const [errors, setErrors] = useState<Record<string, string | undefined>>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const next = {
      email: email.trim() ? undefined : "Enter your staff email",
      code: code.trim() ? undefined : "Enter the setup code your admin gave you",
      password: password.length >= MIN ? undefined : `Use at least ${MIN} characters`,
      again: again === password ? undefined : "The two passwords are not the same",
    };
    setErrors(next);
    setFailure(null);
    if (Object.values(next).some(Boolean)) return;
    setSaving(true);
    try {
      await setPassword(email, code, password);
      void navigate("/login", { replace: true, state: { notice: "Your password is set. Sign in with it now." } });
    } catch (err) {
      setFailure(
        err instanceof ApiError && err.status === 401 ? "The email or the setup code is not right, or the code has expired. Ask your admin for a new code."
          : err instanceof ApiError && err.status === 422 ? err.message
            : err instanceof ApiError && err.status === 429 ? "Too many attempts. Wait a minute and try again."
              : "Could not save your password. Check your connection and try again.",
      );
      setSaving(false);
    }
  };

  return (
    <main className="setpw">
      <title>Choose your password | RatelDesk</title>
      <form className="card setpw__card" onSubmit={(e) => void submit(e)} noValidate>
        <img src="/ratel_logo.png" alt="Ratel" width="383" height="134" className="setpw__logo" />
        <h1>Choose your password</h1>
        <p className="muted">For a new RatelDesk account, or after an admin reset your password.</p>
        <TextField id="p-email" label="Email" type="email" autoComplete="username" maxLength={120} value={email} onChange={setEmail} error={errors.email} />
        <TextField id="p-code" label="Setup code" autoComplete="one-time-code" maxLength={64} value={code} onChange={setCode} error={errors.code} hint="From your admin. It works once, within 24 hours." />
        <TextField id="p-new" label="New password" type="password" autoComplete="new-password" maxLength={256} value={password} onChange={setPasswordText} error={errors.password} hint={`At least ${MIN} characters. Do not share it, not even with an admin.`} />
        <TextField id="p-again" label="New password again" type="password" autoComplete="new-password" maxLength={256} value={again} onChange={setAgain} error={errors.again} />
        {failure && <div className="alert alert--danger" role="alert">{failure}</div>}
        <button type="submit" className="btn btn--lg" disabled={saving}>{saving ? "Saving..." : "Save password"}</button>
        <Link to="/login">Back to sign in</Link>
      </form>
    </main>
  );
}
