import type { ReactNode, Ref } from "react";

export function AuthPage({
  title,
  children,
  footer,
}: {
  title: string;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <main className="flex min-h-screen items-start justify-center bg-bg px-4 py-12 text-sm">
      <section className="w-full max-w-sm">
        <p className="mb-8 font-mono text-xs text-mut">APRON</p>
        <h1 className="mb-6 text-base font-semibold">{title}</h1>
        {children}
        {footer ? <div className="mt-6 text-xs text-mut">{footer}</div> : null}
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
  required,
  inputRef,
  invalid,
}: {
  label: string;
  name: string;
  type?: "email" | "password" | "text";
  value: string;
  onChange: (value: string) => void;
  autoComplete?: string;
  required?: boolean;
  inputRef?: Ref<HTMLInputElement>;
  invalid?: boolean;
}) {
  return (
    <label className="grid gap-1.5 text-xs text-mut" htmlFor={name}>
      {label}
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
        required={required}
        aria-invalid={invalid || undefined}
        className="border border-line bg-bg px-2.5 py-2 text-sm text-fg outline-none focus:border-acc"
      />
    </label>
  );
}

export function AuthError({ message }: { message: string | null }) {
  return message ? (
    <p role="alert" className="text-xs text-bad">
      {message}
    </p>
  ) : null;
}
