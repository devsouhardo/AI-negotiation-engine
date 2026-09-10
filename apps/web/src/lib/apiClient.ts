import { createApiClient } from "@/api/client";

import { authClient } from "./auth";
import { handleUnauthorized } from "./authRedirect";

export const apiClient = createApiClient({
  baseUrl: import.meta.env.VITE_API_BASE_URL,
  getToken: () =>
    authClient.token().then((response) => response.data?.token ?? null),
});

apiClient.use({
  onResponse: ({ response }) => {
    if (response.status === 401) {
      void handleUnauthorized().catch(() => undefined);
    }
    return response;
  },
});
