import type { ReactElement, ReactNode } from "react";

import { StatusDot, type Tone } from "@/components/ui/status";

export type TierRowProps = {
  order: number;
  title: string;
  /** Amber only when this row carries the button that resolves it. */
  tone: Tone;
  status: string;
  detail?: ReactNode;
  action?: ReactNode;
};

/** One way supplier mail reaches APRON, numbered in the order APRON prefers it. */
export function TierRow({ order, title, tone, status, detail, action }: TierRowProps): ReactElement {
  return (
    <tr className="border-b border-line/50 align-top">
      <td className="py-2 pr-2.5 text-mut">{order}</td>
      <td className="py-2 pr-2.5">{title}</td>
      <td className="whitespace-nowrap py-2 pr-2.5">
        <StatusDot tone={tone}>{status}</StatusDot>
      </td>
      <td className="py-2 pr-2.5 text-mut">{detail}</td>
      <td className="whitespace-nowrap py-2 text-right">{action}</td>
    </tr>
  );
}
