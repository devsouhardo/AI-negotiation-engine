import React, { type ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import type { GuardState } from "@/lib/auth";

const mockedApiClient = vi.hoisted(() => ({
  GET: vi.fn(),
  POST: vi.fn(),
}));

vi.mock("@/lib/apiClient", () => ({
  apiClient: mockedApiClient,
}));

import {
  gateDecision,
  useTenantStatus,
  type GateDecision,
  type TenantStatus,
} from "./tenantGate";

describe("gateDecision", () => {
  type Case = {
    name: string;
    state: GuardState;
    pathname: string;
    tenant: TenantStatus | "pending" | "error";
    isOwner: boolean | undefined;
    expected: GateDecision;
  };

  const cases: Case[] = [
    {
      name: "loading guard state",
      state: "loading",
      pathname: "/",
      tenant: "provisioned",
      isOwner: true,
      expected: { kind: "loading" },
    },
    {
      name: "chromeless path /sign-in renders",
      state: "ready",
      pathname: "/sign-in",
      tenant: "not-provisioned",
      isOwner: false,
      expected: { kind: "render" },
    },
    {
      name: "no-organization on / shows no-organization",
      state: "no-organization",
      pathname: "/",
      tenant: "pending",
      isOwner: undefined,
      expected: { kind: "no-organization" },
    },
    {
      name: "no-organization on /create-organization renders",
      state: "no-organization",
      pathname: "/create-organization",
      tenant: "pending",
      isOwner: undefined,
      expected: { kind: "render" },
    },
    {
      name: "ready on /create-organization renders without probing",
      state: "ready",
      pathname: "/create-organization",
      tenant: "pending",
      isOwner: true,
      expected: { kind: "render" },
    },
    {
      name: "tenant probe pending returns loading",
      state: "ready",
      pathname: "/",
      tenant: "pending",
      isOwner: true,
      expected: { kind: "loading" },
    },
    {
      name: "tenant probe error on / falls back to shell",
      state: "ready",
      pathname: "/",
      tenant: "error",
      isOwner: true,
      expected: { kind: "shell" },
    },
    {
      name: "tenant probe error on /provision falls back to render",
      state: "ready",
      pathname: "/provision",
      tenant: "error",
      isOwner: true,
      expected: { kind: "render" },
    },
    {
      name: "provisioned tenant on / renders shell",
      state: "ready",
      pathname: "/",
      tenant: "provisioned",
      isOwner: true,
      expected: { kind: "shell" },
    },
    {
      name: "provisioned tenant on /provision redirects to /setup",
      state: "ready",
      pathname: "/provision",
      tenant: "provisioned",
      isOwner: true,
      expected: { kind: "redirect", to: "/setup" },
    },
    {
      name: "not-provisioned owner on / redirects to /provision",
      state: "ready",
      pathname: "/",
      tenant: "not-provisioned",
      isOwner: true,
      expected: { kind: "redirect", to: "/provision" },
    },
    {
      name: "not-provisioned owner on /opportunities redirects to /provision",
      state: "ready",
      pathname: "/opportunities",
      tenant: "not-provisioned",
      isOwner: true,
      expected: { kind: "redirect", to: "/provision" },
    },
    {
      name: "not-provisioned owner on /provision renders",
      state: "ready",
      pathname: "/provision",
      tenant: "not-provisioned",
      isOwner: true,
      expected: { kind: "render" },
    },
    {
      name: "not-provisioned with member role pending returns loading",
      state: "ready",
      pathname: "/",
      tenant: "not-provisioned",
      isOwner: undefined,
      expected: { kind: "loading" },
    },
    {
      name: "not-provisioned non-owner on / shows not-set-up",
      state: "ready",
      pathname: "/",
      tenant: "not-provisioned",
      isOwner: false,
      expected: { kind: "not-set-up" },
    },
    {
      name: "not-provisioned non-owner on /provision shows not-set-up",
      state: "ready",
      pathname: "/provision",
      tenant: "not-provisioned",
      isOwner: false,
      expected: { kind: "not-set-up" },
    },
  ];

  it.each(cases)("$name", ({ state, pathname, tenant, isOwner, expected }) => {
    expect(gateDecision({ state, pathname, tenant, isOwner })).toEqual(expected);
  });
});

describe("useTenantStatus", () => {
  function createWrapper() {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    return function Wrapper({ children }: { children: ReactNode }) {
      return React.createElement(QueryClientProvider, { client }, children);
    };
  }

  it("resolves to provisioned when GET /me succeeds", async () => {
    mockedApiClient.GET.mockResolvedValueOnce({ data: { tenant_id: "t-1" } });
    const { result } = renderHook(() => useTenantStatus("org-1"), {
      wrapper: createWrapper(),
    });

    await waitFor(() => {
      expect(result.current.isSuccess).toBe(true);
    });
    expect(result.current.data).toBe("provisioned");
    expect(mockedApiClient.GET).toHaveBeenCalledWith("/me");
  });

  it("resolves to not-provisioned when GET /me returns 403 tenant_not_provisioned", async () => {
    mockedApiClient.GET.mockRejectedValueOnce(
      new ApiError(403, "tenant_not_provisioned", "Tenant not provisioned", undefined, undefined, undefined),
    );
    const { result } = renderHook(() => useTenantStatus("org-1"), {
      wrapper: createWrapper(),
    });

    await waitFor(() => {
      expect(result.current.isSuccess).toBe(true);
    });
    expect(result.current.data).toBe("not-provisioned");
  });

  it("isError when GET /me fails with another status", async () => {
    mockedApiClient.GET.mockRejectedValueOnce(
      new ApiError(500, "internal_error", "Server error", undefined, undefined, undefined),
    );
    const { result } = renderHook(() => useTenantStatus("org-1"), {
      wrapper: createWrapper(),
    });

    await waitFor(() => {
      expect(result.current.isError).toBe(true);
    });
  });

  it("does not call GET when organizationId is null", () => {
    mockedApiClient.GET.mockClear();
    const { result } = renderHook(() => useTenantStatus(null), {
      wrapper: createWrapper(),
    });

    expect(result.current.fetchStatus).toBe("idle");
    expect(mockedApiClient.GET).not.toHaveBeenCalled();
  });
});
