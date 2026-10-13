import type { ReactElement } from "react";

import { Icon, type IconName } from "@/components/ui/icons";

const STEPS: ReadonlyArray<{ icon: IconName; label: string; line: string }> = [
  { icon: "bringIn", label: "Bring in", line: "Forward or drop quotes, invoices and contracts." },
  { icon: "check", label: "Check", line: "Answer the few questions APRON will not guess." },
  { icon: "find", label: "Find", line: "Savings checked against your own prices." },
  { icon: "negotiate", label: "Negotiate", line: "APRON drafts the ask; every number has a source." },
  { icon: "approve", label: "Approve", line: "Big steps wait for a named person." },
  { icon: "prove", label: "Prove", line: "Counted only when a later invoice shows it." },
];

const NEVER_SENDS = "APRON never sends email. Every message opens in your own mail app for you to send.";

/** Sign-in's right half: what APRON does in six lines, or the organization an invitee is joining. */
export function Journey({ joining }: { joining?: string | undefined }): ReactElement {
  return (
    <>
      {joining ? (
        <>
          <p className="text-xs text-mut">You are joining</p>
          <p className="mb-1.5 text-base font-semibold">{joining}</p>
        </>
      ) : (
        <p className="text-[15px] font-semibold">From a supplier email to a proven saving</p>
      )}
      <ol className="mt-3.5 grid gap-1">
        {STEPS.map((step) => (
          <li key={step.label} className="grid grid-cols-[30px_1fr] items-start gap-x-3">
            <span className="grid size-7 place-items-center rounded-full border border-[#2f2f2f] text-mut">
              <Icon name={step.icon} className="size-3.5" />
            </span>
            <span>
              <span className="block text-[13px] font-medium">{step.label}</span>
              <span className="text-xs text-mut">{step.line}</span>
            </span>
          </li>
        ))}
      </ol>
      <p className="mt-[22px] text-xs text-mut">{NEVER_SENDS}</p>
    </>
  );
}

/** The journey shrunk to one line under the form on a phone. */
export function journeyLine(joining: string | undefined): string {
  return joining
    ? `You are joining ${joining}. APRON never sends email; you send it from your own mail app.`
    : "From a supplier email to a proven saving. APRON never sends email; you send it from your own mail app.";
}
