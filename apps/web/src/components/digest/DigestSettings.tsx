import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { formatTenantDate } from "@/lib/tenantTime";

type Settings = components["schemas"]["DigestSettingsOut"];

export const TENANT_OFF_NOTE = "The digest is off for your whole workspace. An admin can turn it on in Setup.";
export const NOT_SET_UP_NOTE = "Email sending is not set up in this deployment.";

/** "Monday Oct 19, 07:00": the next send in the tenant's timezone. */
export function nextSendText(value: string, timezone: string | undefined): string {
  const weekday = formatTenantDate(value, timezone, { weekday: "long" });
  const day = formatTenantDate(value, timezone, { month: "short", day: "numeric" });
  const clock = formatTenantDate(value, timezone, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  return `${weekday} ${day}, ${clock}`;
}

function switchNote(settings: Settings, timezone: string | undefined): string | null {
  if (!settings.tenant_digest_enabled) return null;
  if (settings.digest_opt_out) return "Off. You will not receive the Monday digest.";
  return settings.next_send_at === null
    ? `Mondays at 07:00, to ${settings.to}`
    : `Next: ${nextSendText(settings.next_send_at, timezone)}, to ${settings.to}`;
}

export type SendTestState = { tone: "ok" | "bad"; text: string } | null;

export type DigestSettingsProps = {
  settings: Settings;
  isAdmin: boolean;
  timezone: string | undefined;
  /** The switch's new position: true to receive the digest. Stored as the opt-out, inverted. */
  onReceive: (receive: boolean) => void;
  onSendTest: () => void;
  sending: boolean;
  sendTestState: SendTestState;
};

/** Your own digest switch with when the next one goes out, the test send, and the workspace setting. */
export function DigestSettings({
  settings,
  isAdmin,
  timezone,
  onReceive,
  onSendTest,
  sending,
  sendTestState,
}: DigestSettingsProps): ReactElement {
  const tenantOff = !settings.tenant_digest_enabled;
  const note = switchNote(settings, timezone);
  return (
    <div className="text-xs">
      <h2 className="mb-1.5 text-[12.5px] font-semibold">Your digest</h2>
      <div className="flex items-start gap-2">
        {/* A native checkbox so the click flips it synchronously; the key remounts it
            whenever the stored value changes (a saved response or a reverted error). */}
        <input
          key={String(settings.digest_opt_out)}
          id="digest-switch"
          type="checkbox"
          role="switch"
          aria-describedby={note === null ? undefined : "digest-switch-note"}
          defaultChecked={!settings.digest_opt_out}
          disabled={tenantOff}
          onChange={(event) => {
            onReceive(event.target.checked);
          }}
          className="relative mt-px h-4 w-7 shrink-0 cursor-pointer appearance-none rounded-full bg-[#2a2a2a] transition-colors duration-150 before:absolute before:left-0.5 before:top-0.5 before:size-3 before:rounded-full before:bg-idle before:transition-[left] before:duration-150 checked:bg-fg checked:before:left-3.5 checked:before:bg-bg disabled:cursor-not-allowed disabled:opacity-40"
        />
        <div>
          <label htmlFor="digest-switch">Send me the Monday digest</label>
          {note === null ? null : (
            <p id="digest-switch-note" className="mt-[3px] text-[11.5px] text-mut">
              {note}
            </p>
          )}
        </div>
      </div>
      {tenantOff ? (
        <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2.5 border-l-2 border-[#444] bg-[#0a0a0a] px-2.5 py-[7px] text-mut">
          <span>{TENANT_OFF_NOTE}</span>
          {isAdmin ? (
            <Link to="/setup" className={buttonClass("secondary", "sm")}>
              Open Setup
            </Link>
          ) : null}
        </div>
      ) : null}

      {isAdmin ? (
        <div className="mt-3.5 flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={onSendTest}
            disabled={!settings.send_test_available || sending}
            title={settings.send_test_available ? undefined : NOT_SET_UP_NOTE}
            className={buttonClass("secondary", "sm")}
          >
            {sending ? "Sending" : "Send test to me"}
          </button>
          {!settings.send_test_available ? (
            <span className="text-mut">{NOT_SET_UP_NOTE}</span>
          ) : sendTestState === null ? null : (
            <span role="status" className={`text-[11.5px] ${sendTestState.tone === "ok" ? "text-ok" : "text-bad"}`}>
              {sendTestState.text}
            </span>
          )}
        </div>
      ) : null}

      <h2 className="mb-1.5 mt-[18px] text-[12.5px] font-semibold">Workspace</h2>
      <p className="text-mut">
        {tenantOff ? "Off for everyone." : "On for everyone. Each person can turn their own off."}
        {isAdmin ? null : " An admin can change it in Setup."}
      </p>
      {isAdmin ? (
        <Link to="/setup" className="text-[11.5px] text-fg underline decoration-[#555] underline-offset-2">
          Change in Setup
        </Link>
      ) : null}
    </div>
  );
}
