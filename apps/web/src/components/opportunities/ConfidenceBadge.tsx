import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { StatusDot, type Tone } from "@/components/ui/status";

type Confidence = components["schemas"]["OpportunityConfidence"];

const CONFIDENCE_WORDS: Record<Confidence, string> = {
  verified: "Verified",
  probable: "Probable",
  unverified: "Unverified",
};

/** Confidence as a word. Only Verified is green; the others wait on a person, said where the action is. */
export function ConfidenceBadge({
  confidence,
  tone = confidence === "verified" ? "ok" : "idle",
}: {
  confidence: Confidence;
  tone?: Tone;
}): ReactElement {
  return <StatusDot tone={tone}>{CONFIDENCE_WORDS[confidence]}</StatusDot>;
}
