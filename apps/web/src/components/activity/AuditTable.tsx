import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";
import { formatTenantDateTime, useTenantTimezone } from "@/lib/tenantTime";

import { DebouncedInput } from "./DebouncedInput";
import { RecordLink } from "./RecordLink";
import { RECORD_OPTIONS, auditAction, auditActor, auditChange, recordLabel } from "./words";

type AuditRow = components["schemas"]["AuditOut"];

export type AuditFilter = {
  entity_type?: string;
  entity_id?: string;
  /** What a person calls the record: a supplier, item or file name, a contract reference (#796). */
  entity_name?: string;
};

const KEYS = ["entity_type", "entity_id", "entity_name"] as const;

/** The audit tab's filter comes from the URL so other screens can deep link
 *  (`/activity?tab=audit&entity_type=negotiation&entity_id=<id>`). */
export function auditFilterFromSearch(search: Record<string, unknown>): AuditFilter {
  const filter: AuditFilter = {};
  for (const key of KEYS) {
    const value = search[key];
    if (typeof value === "string" && value !== "") filter[key] = value;
  }
  return filter;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The API takes only a whole entity id; anything else typed is a name. */
export function isEntityId(value: string): boolean {
  return UUID.test(value.trim());
}

/** Drop a key instead of writing `undefined` (exactOptionalPropertyTypes). */
export function withFilterValue(filter: AuditFilter, key: keyof AuditFilter, value: string): AuditFilter {
  return auditFilterFromSearch({ ...filter, [key]: value });
}

/** "Find a record" takes a pasted id or a name; either replaces the other. */
function withFound(filter: AuditFilter, value: string): AuditFilter {
  const text = value.trim();
  return auditFilterFromSearch({ entity_type: filter.entity_type, [isEntityId(text) ? "entity_id" : "entity_name"]: text });
}

export type AuditTableProps = {
  /** `undefined` until a page has loaded: the filters stay usable and the caller shows the wait or the error. */
  rows: AuditRow[] | undefined;
  filter: AuditFilter;
  onFilter: (filter: AuditFilter) => void;
};

/** Every run, decision and approval newest first: when, who, what in words, and what changed. */
export function AuditTable({ rows, filter, onFilter }: AuditTableProps): ReactElement {
  const timezone = useTenantTimezone();
  const type = filter.entity_type;
  return (
    <div>
      <div className="mb-2 mt-3 flex flex-wrap items-center gap-3 text-xs">
        <label className="flex items-center gap-1.5 text-mut">
          Record
          <select
            value={type ?? ""}
            onChange={(event) => {
              onFilter(withFilterValue(filter, "entity_type", event.target.value));
            }}
            className="rounded-md border border-line bg-bg px-1.5 py-0.5 text-fg"
          >
            <option value="">Any record</option>
            {RECORD_OPTIONS.map(([code, words]) => (
              <option key={code} value={code}>
                {words}
              </option>
            ))}
            {type !== undefined && !RECORD_OPTIONS.some(([code]) => code === type) ? (
              <option value={type}>{recordLabel(type)}</option>
            ) : null}
          </select>
        </label>
        <DebouncedInput
          label="Find a record"
          placeholder="a name or its id"
          value={filter.entity_name ?? filter.entity_id ?? ""}
          onCommit={(value) => {
            onFilter(withFound(filter, value));
          }}
          className="w-[150px]"
        />
      </div>
      {rows === undefined ? null : rows.length === 0 ? (
        Object.keys(filter).length > 0 ? (
          <EmptyState
            title="Nothing recorded for this record."
            reason="Nothing happened to it yet, or no record goes by that name."
            actions={
              <button
                type="button"
                className={buttonClass("secondary", "sm")}
                onClick={() => {
                  onFilter({});
                }}
              >
                Clear filters
              </button>
            }
          />
        ) : (
          <EmptyState
            title="Nothing recorded yet."
            reason="Every AI run, tool call, decision and approval is written here as it happens."
          />
        )
      ) : (
        // Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable).
        <div className="overflow-x-auto" tabIndex={0} aria-label="Audit log">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-[11px] text-dim">
                <th className="py-1.5 pr-3 font-normal">When</th>
                <th className="py-1.5 pr-3 font-normal">Who</th>
                <th className="py-1.5 pr-3 font-normal">What</th>
                <th className="py-1.5 font-normal">Change</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr
                  key={row.id}
                  data-testid={`audit-row-${row.id}`}
                  data-action={row.action}
                  className="border-t border-[#161616] align-top"
                >
                  <td className="whitespace-nowrap py-1.5 pr-3 text-dim">
                    {formatTenantDateTime(row.created_at, timezone)}
                  </td>
                  <td className="whitespace-nowrap py-1.5 pr-3">{auditActor(row)}</td>
                  <td className="py-1.5 pr-3">
                    {auditAction(row.action)}
                    {row.entity_name === null ? null : (
                      <span className="text-mut">
                        {" · "}
                        {row.entity_link === null ? (
                          row.entity_name
                        ) : (
                          <RecordLink link={row.entity_link} className="text-fg underline decoration-[#555] underline-offset-2">
                            {row.entity_name}
                          </RecordLink>
                        )}
                      </span>
                    )}
                  </td>
                  <td className="break-words py-1.5 text-mut">{auditChange(row.before, row.after)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
