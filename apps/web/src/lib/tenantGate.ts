import { useQuery } from "@tanstack/react-query";

import { isApiError } from "@/api/client";
import { apiClient } from "@/lib/apiClient";
import type { GuardState } from "@/lib/auth";

export const CHROMELESS_PATHS = new Set([
  "/privacy",
  "/sign-in",
  "/sign-up",
  "/verify",
  "/forgot-password",
  "/reset-password",
  "/accept-invitation",
]);

export type TenantStatus = "provisioned" | "not-provisioned";

// Pure decision used by OrganizationGate; unit-tested directly.
export type GateDecision =
  | { kind: "loading" }
  | { kind: "render" }
  | { kind: "shell" }
  | { kind: "no-organization" }
  | { kind: "not-set-up" }
  | { kind: "redirect"; to: "/provision" | "/setup" };

export function gateDecision(input: {
  state: GuardState;
  pathname: string;
  tenant: TenantStatus | "pending" | "error";
  isOwner: boolean | undefined;
}): GateDecision {
  const { state, pathname, tenant, isOwner } = input;
  if (state === "loading") return { kind: "loading" };
  if (state === "signed-out") return { kind: "render" };
  if (CHROMELESS_PATHS.has(pathname)) return { kind: "render" };
  if (state === "no-organization") {
    return pathname === "/create-organization"
      ? { kind: "render" }
      : { kind: "no-organization" };
  }
  if (pathname === "/create-organization") return { kind: "render" };
  if (tenant === "pending") return { kind: "loading" };
  if (tenant === "error") {
    return pathname === "/provision" ? { kind: "render" } : { kind: "shell" };
  }
  if (tenant === "provisioned") {
    return pathname === "/provision"
      ? { kind: "redirect", to: "/setup" }
      : { kind: "shell" };
  }
  // tenant is narrowed to "not-provisioned"
  if (isOwner === undefined) return { kind: "loading" };
  if (isOwner) {
    return pathname === "/provision"
      ? { kind: "render" }
      : { kind: "redirect", to: "/provision" };
  }
  return { kind: "not-set-up" };
}

export function useTenantStatus(organizationId: string | null) {
  return useQuery({
    queryKey: ["tenant-status", organizationId],
    enabled: organizationId !== null,
    retry: false,
    staleTime: Infinity,
    // Runs while a booted or switching tab holds every other query: its answer ends the hold.
    networkMode: "always",
    queryFn: async (): Promise<TenantStatus> => {
      try {
        await apiClient.GET("/me");
        return "provisioned";
      } catch (error) {
        if (
          isApiError(error) &&
          error.status === 403 &&
          error.type === "tenant_not_provisioned"
        ) {
          return "not-provisioned";
        }
        throw error;
      }
    },
  });
}
