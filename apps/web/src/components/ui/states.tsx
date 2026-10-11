import type { ReactElement, ReactNode } from "react";

/** A static placeholder block. Skeletons never shimmer: they hold the content's shape until it arrives. */
export function Skeleton({ className = "h-2.5 w-full" }: { className?: string }): ReactElement {
  return <span aria-hidden="true" className={`block rounded bg-sur2 ${className}`} />;
}

const ROW_WIDTHS = ["w-4/5", "w-3/5", "w-11/12", "w-2/3", "w-1/2", "w-3/4"] as const;

/** Table-shaped placeholder: `rows` rows of `columns` bars, announced once as loading. */
export function SkeletonRows({
  rows = 5,
  columns = 5,
  label,
}: {
  rows?: number;
  columns?: number;
  label: string;
}): ReactElement {
  return (
    <div role="status" aria-label={label} className="mt-4">
      {Array.from({ length: rows }, (_, row) => (
        <div
          key={row}
          className="grid items-center gap-4 border-b border-line/50 py-3.5"
          style={{ gridTemplateColumns: `2fr repeat(${(columns - 1).toString()}, 1fr)` }}
        >
          {Array.from({ length: columns }, (_, column) => (
            <Skeleton
              key={column}
              className={`h-2.5 ${ROW_WIDTHS[(row + column) % ROW_WIDTHS.length] ?? "w-full"}`}
            />
          ))}
        </div>
      ))}
    </div>
  );
}

/** An empty list explained: why it is empty and what fills it, with the action that does. */
export function EmptyState({
  title,
  reason,
  actions,
}: {
  title: string;
  reason?: ReactNode;
  actions?: ReactNode;
}): ReactElement {
  return (
    <div className="mt-6 max-w-xl animate-fade text-xs">
      <p className="text-sm font-semibold">{title}</p>
      {reason ? <p className="mt-1 text-mut">{reason}</p> : null}
      {actions ? <div className="mt-3 flex flex-wrap gap-2">{actions}</div> : null}
    </div>
  );
}

/**
 * A failed load. When older data is still on screen the caller keeps rendering it
 * and this says so; nothing goes blank.
 */
export function ErrorState({
  message,
  onRetry,
  stale = false,
}: {
  message: string;
  onRetry?: () => void;
  stale?: boolean;
}): ReactElement {
  return (
    <div role="alert" className="mt-4 border-l-2 border-bad bg-[#0e0606] px-3 py-2 text-xs">
      <p className="text-mut">
        {message}
        {stale ? " Showing what loaded before." : ""}
      </p>
      {onRetry ? (
        <button
          type="button"
          className="mt-2 rounded-md border border-line px-3 py-1 text-fg hover:border-fg"
          onClick={onRetry}
        >
          Try again
        </button>
      ) : null}
    </div>
  );
}
