import type { ReactElement, ReactNode } from "react";

/**
 * A list with the selected record beside it (Suppliers, Items, Contracts, AI runs).
 * From md up the two sit side by side; on a phone the record replaces the list while one is
 * selected, with a back button, so a link to a record opens it as its own screen.
 */
export function ListDetail({
  list,
  detail,
  placeholder,
  backLabel,
  onBack,
  listWidth = "380px",
}: {
  list: ReactNode;
  /** The selected record, or null when nothing is selected. */
  detail: ReactNode;
  /** What the empty right half says, e.g. "Pick a supplier to see its spend, prices and documents." */
  placeholder: string;
  /** The phone back button, e.g. "Suppliers"; it clears the selection. */
  backLabel: string;
  onBack: () => void;
  listWidth?: "340px" | "380px" | "420px";
}): ReactElement {
  const open = detail !== null;
  return (
    <div className={`mt-4 grid overflow-hidden rounded-[10px] border border-line md:min-h-[470px] ${GRID[listWidth]}`}>
      <div className={`min-w-0 border-line md:block md:border-r ${open ? "hidden" : ""}`}>{list}</div>
      <div className={`min-w-0 ${open ? "" : "hidden md:block"}`}>
        {open ? (
          <>
            <button
              type="button"
              className="px-4 pt-3 text-xs text-mut hover:text-fg md:hidden"
              onClick={onBack}
            >
              ‹ {backLabel}
            </button>
            {detail}
          </>
        ) : (
          <p className="p-5 text-xs text-dim">{placeholder}</p>
        )}
      </div>
    </div>
  );
}

// Literal class names so Tailwind generates them.
const GRID = {
  "340px": "md:grid-cols-[340px_minmax(0,1fr)]",
  "380px": "md:grid-cols-[380px_minmax(0,1fr)]",
  "420px": "md:grid-cols-[420px_minmax(0,1fr)]",
} as const;
