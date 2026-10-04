import type { ReactElement } from "react";

import type { DraftField, PolicyDraft } from "./policyDraft";

export type RoutingFormProps = {
  draft: PolicyDraft;
  readOnly: boolean;
  onChange: <K extends DraftField>(field: K, value: PolicyDraft[K]) => void;
};

export function RoutingForm({ draft, readOnly, onChange }: RoutingFormProps): ReactElement {
  return (
    <div
      className="overflow-x-auto"
      tabIndex={0}
      aria-label="Routing"
    >
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <table className="w-full text-xs">
        <tbody>
          <tr className="border-b border-line/60">
            <td className="py-2 pr-3">
              <label htmlFor="policy-auto_send_low_risk">Low risk auto-send</label>
            </td>
            <td className="py-2">
              <input
                id="policy-auto_send_low_risk"
                type="checkbox"
                checked={draft.auto_send_low_risk}
                disabled={readOnly}
                onChange={(event) => {
                  onChange("auto_send_low_risk", event.target.checked);
                }}
              />{" "}
              {draft.auto_send_low_risk ? "on" : "off"}
            </td>
          </tr>
          <tr className="border-b border-line/60">
            <td className="py-2 pr-3">
              <label htmlFor="policy-medium_requires_approval">Medium risk requires approval</label>
            </td>
            <td className="py-2">
              <input
                id="policy-medium_requires_approval"
                type="checkbox"
                checked={draft.medium_requires_approval}
                disabled={readOnly}
                onChange={(event) => {
                  onChange("medium_requires_approval", event.target.checked);
                }}
              />{" "}
              {draft.medium_requires_approval ? "yes" : "no (auto-send)"}
            </td>
          </tr>
          <tr className="border-b border-line/60">
            <td className="py-2 pr-3">High risk</td>
            <td className="py-2 text-mut">Admin approval, always</td>
          </tr>
          <tr>
            <td className="py-2 pr-3">Critical</td>
            <td className="py-2 text-mut">Admin approval, mandatory, not configurable</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}
