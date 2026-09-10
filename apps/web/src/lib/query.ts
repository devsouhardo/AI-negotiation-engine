import { MutationCache, QueryCache, QueryClient } from "@tanstack/react-query";

import { handleApiError } from "./authRedirect";

function handleQueryError(error: unknown): void {
  void handleApiError(error).catch(() => undefined);
}

export const queryClient = new QueryClient({
  queryCache: new QueryCache({ onError: handleQueryError }),
  mutationCache: new MutationCache({ onError: handleQueryError }),
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});
