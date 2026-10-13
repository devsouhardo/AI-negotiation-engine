import { useMutation } from "@tanstack/react-query";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";

import { isApiError } from "@/api/client";
import { apiClient } from "@/lib/apiClient";

// Nylas sends the buyer's browser here after hosted auth. The code is forwarded
// to the API with this user's own bearer token, so the API takes the tenant
// from the token and never from anything Nylas put in the URL.
export const Route = createFileRoute("/integrations/mailbox/callback")({
  component: MailboxCallback,
  validateSearch: (
    search: Record<string, unknown>,
  ): {
    code?: string | undefined;
    state?: string | undefined;
    error?: string | undefined;
  } => ({
    code: typeof search.code === "string" ? search.code : undefined,
    state: typeof search.state === "string" ? search.state : undefined,
    error: typeof search.error === "string" ? search.error : undefined,
  }),
});

export const STATE_KEY = "nylas.connect.state";

function MailboxCallback() {
  const { code, state, error } = Route.useSearch();
  const navigate = useNavigate();
  const started = useRef(false);

  const exchange = useMutation({
    mutationFn: async (payload: { code: string; state: string | null }) => {
      const { data } = await apiClient.POST("/mailboxes/callback", {
        body: payload,
      });
      return data;
    },
    onSuccess: () => {
      void navigate({ to: "/setup/mailboxes", replace: true });
    },
  });

  // The state stored at connect, read once so clearing it below does not turn
  // a later render into a mismatch.
  const [expected] = useState(() =>
    globalThis.sessionStorage.getItem(STATE_KEY),
  );
  // Login CSRF guard: without a match this could be an attacker's code, and
  // exchanging it would connect their mailbox to this user's tenant.
  const stateMatches = state !== undefined && state === expected;

  useEffect(() => {
    // React 19 strict mode mounts effects twice and the code is single use, so
    // a second exchange would fail against Nylas with a confusing error.
    if (started.current || code === undefined || error !== undefined) return;
    if (!stateMatches) return;
    started.current = true;
    globalThis.sessionStorage.removeItem(STATE_KEY);
    exchange.mutate({ code, state });
  }, [code, error, exchange, state, stateMatches]);

  const stateMismatch =
    code !== undefined && error === undefined && !stateMatches;

  return (
    <div className="mx-auto max-w-2xl p-4 text-sm">
      <h1 className="text-base font-semibold">Connecting mailbox</h1>
      {error !== undefined && (
        <p className="mt-2 text-mut">
          Nylas returned an error: {error}. Nothing was connected.
        </p>
      )}
      {code === undefined && error === undefined && (
        <p className="mt-2 text-mut">
          This page expects a connect code. Start from Setup.
        </p>
      )}
      {stateMismatch && (
        <p role="alert" className="mt-2 text-bad">
          This callback did not come from a connect started in this browser.
          Nothing was connected.
        </p>
      )}
      {exchange.isPending && <p className="mt-2 text-mut">Working</p>}
      {exchange.isError && (
        <p className="mt-2 text-mut">
          {isApiError(exchange.error)
            ? `${exchange.error.title}. ${exchange.error.detail ?? ""}`
            : "The mailbox could not be connected."}
        </p>
      )}
      <Link className="mt-5 inline-block text-xs underline underline-offset-2" to="/setup/mailboxes">
        Back to mailboxes
      </Link>
    </div>
  );
}
