import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";

type Settings = components["schemas"]["DigestSettingsOut"];

export type DigestSettingsProps = {
  settings: Settings;
  isAdmin: boolean;
  onOptOut: (optOut: boolean) => void;
  onSendTest: () => void;
  sendTestState: string | null;
};

export const TENANT_OFF_NOTE = "The digest is off for your whole workspace. An admin can turn it on in Setup.";
export const NOT_CONFIGURED_NOTE = "Email sending is not configured in this deployment";

export function DigestSettings({
  settings,
  isAdmin,
  onOptOut,
  onSendTest,
  sendTestState,
}: DigestSettingsProps): ReactElement {
  const tenantOff = !settings.tenant_digest_enabled;
  return (
    <div className="space-y-2 text-xs">
      <label className="flex items-center gap-2">
        {/* Uncontrolled so the click flips it synchronously; the key remounts it
            whenever the stored value changes (a saved response or a reverted error). */}
        <input
          key={String(settings.digest_opt_out)}
          type="checkbox"
          defaultChecked={settings.digest_opt_out}
          disabled={tenantOff}
          onChange={(event) => {
            onOptOut(event.target.checked);
          }}
        />
        Opt out of the weekly digest
      </label>
      {tenantOff ? (
        <p className="flex flex-wrap items-center gap-2 text-mut">
          <span>{TENANT_OFF_NOTE}</span>
          {isAdmin ? (
            <a className={buttonClass("secondary", "sm")} href="/setup">
              Open Setup
            </a>
          ) : null}
        </p>
      ) : (
        <p className="text-mut">
          {settings.digest_opt_out
            ? "You will not receive the Monday digest."
            : "Sent Monday 07:00 to your own inbox."}
        </p>
      )}
      {isAdmin ? (
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onSendTest}
            disabled={!settings.send_test_available}
            title={settings.send_test_available ? undefined : NOT_CONFIGURED_NOTE}
            className={buttonClass("secondary", "sm")}
          >
            Send test to me
          </button>
          <span className="text-mut">
            {settings.send_test_available ? sendTestState : NOT_CONFIGURED_NOTE}
          </span>
        </div>
      ) : null}
    </div>
  );
}
