import type { HTMLAttributes, ReactNode } from "react";

// A labelled input with its error or hint tied to it, so a screen reader reads them together.
export function TextField({ id, label, value, onChange, error, hint, type = "text", autoComplete, inputMode, disabled, maxLength }: {
  id: string; label: string; value: string; onChange: (value: string) => void; error?: string; hint?: ReactNode; type?: string; autoComplete?: string; inputMode?: HTMLAttributes<HTMLInputElement>["inputMode"]; disabled?: boolean; maxLength?: number;
}) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} className="input" type={type} value={value} autoComplete={autoComplete} inputMode={inputMode} disabled={disabled} maxLength={maxLength}
        aria-invalid={!!error} aria-describedby={error || hint ? `${id}-note` : undefined} onChange={(e) => onChange(e.target.value)} />
      {error ? <span className="field__error" id={`${id}-note`}>{error}</span> : hint ? <span className="field__hint" id={`${id}-note`}>{hint}</span> : null}
    </div>
  );
}

// The admin's own password, asked for on every account change (ADR 0020).
export const OwnPasswordField = ({ id, value, onChange, error }: { id: string; value: string; onChange: (value: string) => void; error?: string }) => (
  <TextField id={id} label="Your own password" type="password" autoComplete="current-password" maxLength={1024} value={value} onChange={onChange} error={error} hint="To confirm it is you. Five wrong tries lock your account for 15 minutes." />
);
