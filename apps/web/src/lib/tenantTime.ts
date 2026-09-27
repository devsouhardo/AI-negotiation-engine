import { useQuery } from "@tanstack/react-query";

import { apiClient } from "@/lib/apiClient";

export function useTenantTimezone(): string | undefined {
  const query = useQuery({
    queryKey: ["settings-display"],
    queryFn: async () => {
      const { data } = await apiClient.GET("/settings/display");
      if (!data) throw new Error("No display settings returned");
      return data;
    },
    // Timezone changes rarely; avoid a refetch storm across every date cell on a page.
    staleTime: 5 * 60 * 1000,
  });
  return query.data?.timezone;
}

export function formatTenantDate(
  value: string,
  timezone: string | undefined,
  options: Intl.DateTimeFormatOptions = { dateStyle: "medium", timeStyle: "short" },
): string {
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return value;
  const withZone = timezone === undefined ? options : { ...options, timeZone: timezone };
  return new Intl.DateTimeFormat(undefined, withZone).format(date);
}
