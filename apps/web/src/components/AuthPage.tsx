import type { ReactNode, Ref } from "react";

export const authLinkClass =
  "inline-flex min-h-11 items-center text-fg underline";

export const authButtonClass =
  "min-h-11 border border-fg px-3 text-xs text-fg hover:bg-fg hover:text-bg disabled:opacity-50";

export function AuthPage({
  title,
  children,
  footer,
}: {
  title: string;
  children: ReactNode;
  footer?: ReactNode | undefined;
}) {
  return (
    <main className="flex min-h-screen items-start justify-center bg-bg px-4 py-12 text-sm">
      <section className="w-full max-w-sm">
        <p className="mb-8 font-mono text-xs text-mut">APRON</p>
        <h1 className="mb-6 text-base font-semibold">{title}</h1>
        {children}
        {footer ? (
          <div className="mt-6 flex flex-wrap items-center gap-x-2 text-xs text-mut">
            {footer}
          </div>
        ) : null}
      </section>
    </main>
  );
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
  autoFocus,
  inputRef,
  maxLength,
}: {
  label: string;
  name: string;
  type?: "email" | "password" | "text" | undefined;
  value: string;
  onChange: (value: string) => void;
  autoComplete?: string | undefined;
  error?: string | undefined;
  hint?: string | undefined;
  autoFocus?: boolean | undefined;
  inputRef?: Ref<HTMLInputElement> | undefined;
  maxLength?: number | undefined;
}) {
  const describedBy =
    [hint ? `${name}-hint` : undefined, error ? `${name}-error` : undefined]
      .filter(Boolean)
      .join(" ") || undefined;

  return (
    <div className="grid gap-1.5">
      <label className="text-xs text-mut" htmlFor={name}>
        {label}
      </label>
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
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
        className={`border bg-bg px-2.5 py-2 text-sm text-fg outline-none focus:border-acc ${
          error ? "border-bad" : "border-line"
        }`}
      />
      {hint ? (
        <p id={`${name}-hint`} className="text-xs text-mut">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={`${name}-error`} className="text-xs text-bad">
          {error}
        </p>
      ) : null}
    </div>
  );
}

export function AuthError({ message }: { message: string | null }) {
  return message ? (
    <p role="alert" className="text-xs text-bad">
      {message}
    </p>
  ) : null;
}
