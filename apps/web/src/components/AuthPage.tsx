import { useEffect } from "react";
import type { ReactNode, Ref } from "react";

// The account pages' look from the approved mock (round 3, "01 Account pages"): the APRON mark in mono,
// a 20px title and a 340px column of 38px inputs and 40px full-width buttons.

/** An underlined text action: footer links, "Forgot password?" beside a label, "Sign out". */
export const authLinkClass =
  "inline-flex min-h-6 items-center text-xs text-fg underline underline-offset-2 hover:text-mut";

/** A full-width account button for <button> and <Link> alike: primary white, secondary outlined. */
export function authButtonClass(variant: "primary" | "secondary" = "primary"): string {
  const base =
    "flex h-10 w-full items-center justify-center rounded-lg text-[13px] transition-colors duration-150 disabled:cursor-not-allowed";
  return variant === "primary"
    ? `${base} bg-fg font-semibold text-bg hover:bg-fg/85 disabled:bg-[#1c1c1c] disabled:text-mut`
    : `${base} border border-[#2f2f2f] font-medium text-fg hover:border-fg disabled:text-mut`;
}

/**
 * One account page. `aside` adds the right half at md and up (sign-in's journey); `phoneLine`
 * is its one-line stand-in under the form below md.
 */
export function AuthPage({
  title,
  intro,
  children,
  footer,
  aside,
  phoneLine,
}: {
  title: string;
  intro?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  aside?: ReactNode;
  phoneLine?: ReactNode;
}) {
  useEffect(() => {
    document.title = `${title} · APRON`;
  }, [title]);

  const column = (
    <section className="mx-auto w-full max-w-[340px]">
      <p className="mb-[26px] font-mono text-xs font-bold tracking-[0.12em]">APRON</p>
      <h1 className="mb-4 text-xl font-semibold tracking-[-0.01em]">{title}</h1>
      {intro ? <p className="mb-3.5 text-mut">{intro}</p> : null}
      {children}
      {footer ? (
        <div className="mt-[18px] flex flex-wrap items-center gap-2 text-xs text-mut">{footer}</div>
      ) : null}
      {phoneLine ? (
        <p className="mt-7 border-t border-line pt-3.5 text-xs text-mut md:hidden">{phoneLine}</p>
      ) : null}
    </section>
  );

  return (
    <main className="min-h-screen bg-bg text-[13px] leading-normal text-fg">
      {aside ? (
        <div className="grid min-h-screen md:grid-cols-2">
          <div className="px-4 py-16 md:px-8">{column}</div>
          <aside className="hidden border-l border-line px-8 py-16 md:block lg:px-[70px]">
            <div className="max-w-[440px]">{aside}</div>
          </aside>
        </div>
      ) : (
        <div className="px-4 py-16">{column}</div>
      )}
    </main>
  );
}

/** The address being signed in, with the way back to change it (password step, unverified). */
export function AuthWho({ email, onChange }: { email: string; onChange: () => void }) {
  return (
    <div className="mb-3.5 flex items-center justify-between gap-2 rounded-lg border border-line px-[11px] py-2">
      <span className="truncate">{email}</span>
      <button
        type="button"
        aria-label="Change email"
        className="shrink-0 text-xs text-mut underline underline-offset-2 hover:text-fg"
        onClick={onChange}
      >
        Change
      </button>
    </div>
  );
}

const INPUT =
  "h-[38px] w-full rounded-lg border bg-bg px-[11px] text-[13px] text-fg outline-none transition-colors duration-150";

/** Input classes: white border on focus, red with an error, dim while the form is locked. */
export function authInputClass({ error, locked }: { error?: boolean; locked?: boolean } = {}): string {
  if (locked) return `${INPUT} border-[#1c1c1c] text-dim`;
  return `${INPUT} ${error ? "border-bad" : "border-[#2f2f2f] focus:border-fg"}`;
}

/** Label row (with an optional action on the right), the control, then its hint or its error. */
export function AuthFieldFrame({
  label,
  htmlFor,
  action,
  hint,
  error,
  children,
}: {
  label: string;
  htmlFor: string;
  action?: ReactNode;
  hint?: string | undefined;
  error?: string | undefined;
  children: ReactNode;
}) {
  return (
    <div className="mb-3.5 grid gap-1.5">
      <div className="flex items-center justify-between text-xs text-mut">
        <label htmlFor={htmlFor}>{label}</label>
        {action}
      </div>
      {children}
      {error ? (
        <p id={`${htmlFor}-error`} className="text-xs text-bad">
          {error}
        </p>
      ) : hint ? (
        <p id={`${htmlFor}-hint`} className="text-xs text-mut">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

/** The aria-describedby for a field framed by AuthFieldFrame. */
export function describedBy(name: string, { hint, error }: { hint?: string | undefined; error?: string | undefined }): string | undefined {
  if (error) return `${name}-error`;
  return hint ? `${name}-hint` : undefined;
}

export function AuthField({
  label,
  name,
  type = "text",
  value,
  onChange,
  autoComplete,
  error,
  hint,
  action,
  autoFocus,
  inputRef,
  maxLength,
  locked,
}: {
  label: string;
  name: string;
  type?: "email" | "password" | "text" | undefined;
  value: string;
  onChange: (value: string) => void;
  autoComplete?: string | undefined;
  error?: string | undefined;
  hint?: string | undefined;
  action?: ReactNode;
  autoFocus?: boolean | undefined;
  inputRef?: Ref<HTMLInputElement> | undefined;
  maxLength?: number | undefined;
  locked?: boolean | undefined;
}) {
  return (
    <AuthFieldFrame label={label} htmlFor={name} action={action} hint={hint} error={error}>
      <input
        ref={inputRef}
        id={name}
        name={name}
        type={type}
        value={value}
        onChange={(event) => {
          onChange(event.target.value);
        }}
        autoComplete={autoComplete}
        autoFocus={autoFocus}
        maxLength={maxLength}
        readOnly={locked}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(name, { hint, error })}
        className={authInputClass({ error: Boolean(error), locked: Boolean(locked) })}
      />
    </AuthFieldFrame>
  );
}

/** A message where the fix is: red for what went wrong, green for what worked. */
export function AuthMessage({ tone, children }: { tone: "bad" | "ok"; children: ReactNode }) {
  return tone === "bad" ? (
    <p role="alert" className="mb-3.5 border-l-2 border-bad bg-[#0e0606] px-2.5 py-[7px] text-xs text-[#fca5a5]">
      {children}
    </p>
  ) : (
    <p role="status" className="mb-3.5 border-l-2 border-ok bg-[#04100a] px-2.5 py-[7px] text-xs text-[#bbf7d0]">
      {children}
    </p>
  );
}

export function AuthError({ message }: { message: string | null }) {
  return message ? <AuthMessage tone="bad">{message}</AuthMessage> : null;
}
