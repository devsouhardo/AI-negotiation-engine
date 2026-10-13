import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

export function NotFoundState({
  noun,
  backHref,
  backLabel,
}: {
  noun: string;
  backHref: string;
  backLabel: string;
}): ReactElement {
  return (
    <section aria-labelledby="not-found-heading" className="max-w-5xl">
      <Link className="text-xs text-mut underline hover:text-fg" to={backHref}>
        {backLabel}
      </Link>
      <div role="alert" className="mt-4">
        <h1 id="not-found-heading" className="text-lg font-semibold">
          Not found
        </h1>
      </div>
      <p className="mt-1 text-xs text-mut">
        This {noun} does not exist or is not in your workspace.
      </p>
    </section>
  );
}
