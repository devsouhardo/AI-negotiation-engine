import type { ReactElement } from "react";

import { Switch } from "./controls";
import { LimitRow } from "./LimitsForm";
import type { DraftField, PolicyDraft } from "./policyDraft";

export type RoutingFormProps = {
  draft: PolicyDraft;
  readOnly: boolean;
  onChange: <K extends DraftField>(field: K, value: PolicyDraft[K]) => void;
};

const BY_POLICY = "approved by policy, opens for you to send";
const BY_PERSON = "a buyer or admin approves";
const COLUMNS = "grid-cols-[minmax(0,1fr)_60px]";

/** Who approves each risk tier: low and medium are switches, high and critical are fixed. */
export function RoutingForm({ draft, readOnly, onChange }: RoutingFormProps): ReactElement {
  return (
    <div className="text-xs">
      <LimitRow
        id="policy-auto_send_low_risk"
        label="Low risk"
        words={draft.auto_send_low_risk ? BY_POLICY : BY_PERSON}
        columns={COLUMNS}
        control={
          <Switch
            label="Low risk approved by policy"
            describedBy="policy-auto_send_low_risk-words"
            checked={draft.auto_send_low_risk}
            disabled={readOnly}
            onChange={(checked) => {
              onChange("auto_send_low_risk", checked);
            }}
          />
        }
      />
      <LimitRow
        id="policy-medium_requires_approval"
        label="Medium risk"
        words={draft.medium_requires_approval ? BY_PERSON : BY_POLICY}
        columns={COLUMNS}
        control={
          <Switch
            label="Medium risk needs a person"
            describedBy="policy-medium_requires_approval-words"
            checked={draft.medium_requires_approval}
            disabled={readOnly}
            onChange={(checked) => {
              onChange("medium_requires_approval", checked);
            }}
          />
        }
      />
      <LimitRow
        id="policy-high"
        label="High risk"
        words="an admin approves, always"
        columns={COLUMNS}
        control={<span className="text-dim">fixed</span>}
      />
      <LimitRow
        id="policy-critical"
        label="Critical"
        words="an admin approves; cannot be changed"
        columns={COLUMNS}
        control={<span className="text-dim">fixed</span>}
      />
    </div>
  );
}
