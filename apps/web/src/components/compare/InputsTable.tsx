import type { ReactElement } from "react";

import type { components } from "@/api/types";

type CompareInputRow = components["schemas"]["CompareInputRow"];

export function InputsTable({
  inputs,
}: {
  inputs: CompareInputRow[];
}): ReactElement {
  const suppliers = Object.keys(inputs[0]?.cells ?? {});
  return (
    <div
      className="overflow-x-auto"
      tabIndex={0}
      aria-label="Comparison inputs"
    >
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <table
        data-testid="inputs-table"
        className="w-full min-w-[680px] border-collapse text-xs"
      >
        <thead>
          <tr className="border-b border-line text-left text-mut">
            <th className="py-2 pr-4 font-normal">Input</th>
            {suppliers.map((supplier) => (
              <th key={supplier} className="py-2 pr-4 font-normal">
                {supplier}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {inputs.map((input) => (
            <tr key={input.label} className="border-b border-line/60 align-top">
              <td className="whitespace-nowrap py-3 pr-4">{input.label}</td>
              {suppliers.map((supplier) => {
                const cell = input.cells[supplier];
                const resolved = cell?.resolved ?? false;
                return (
                  <td
                    key={supplier}
                    data-testid={`input-cell-${supplier}-${input.label}`}
                    className={`py-3 pr-4 ${resolved ? "text-ok" : "text-bad"}`}
                    title={resolved ? undefined : "This input is unresolved"}
                  >
                    {cell?.value ?? "unresolved"}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
