import { QueryClient, onlineManager } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  clearBoot,
  holdUntilTenantConfirmed,
  persistQueries,
  readBoot,
  releaseTenantHold,
  writeBoot,
} from "./bootCache";

beforeEach(() => {
  sessionStorage.clear();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("boot record", () => {
  it("round-trips, and switching tenant drops the saved queries", () => {
    writeBoot({ orgId: "o1", orgName: "Harbor Fresh Foods Ltd" });
    sessionStorage.setItem("apron:queries", "{}");
    expect(readBoot()).toEqual({ orgId: "o1", orgName: "Harbor Fresh Foods Ltd" });

    writeBoot({ orgId: "o1", orgName: "Harbor Fresh Foods Ltd" });
    expect(sessionStorage.getItem("apron:queries")).toBe("{}");

    writeBoot({ orgId: "o2", orgName: "Nordic Test Co" });
    expect(sessionStorage.getItem("apron:queries")).toBeNull();

    clearBoot();
    expect(readBoot()).toBeNull();
  });

  it("ignores a malformed record", () => {
    sessionStorage.setItem("apron:boot", "{not json");
    expect(readBoot()).toBeNull();
  });
});

describe("persistQueries", () => {
  it("restores the boot tenant's queries as stale and saves changes a second later", () => {
    vi.useFakeTimers();
    const first = new QueryClient();
    writeBoot({ orgId: "o1", orgName: "Harbor" });
    const stop = persistQueries(first);
    first.setQueryData(["documents"], { total: 3 });
    expect(sessionStorage.getItem("apron:queries")).toBeNull();
    vi.advanceTimersByTime(1000);
    expect(sessionStorage.getItem("apron:queries")).toContain('"orgId":"o1"');
    stop();

    const reloaded = new QueryClient();
    persistQueries(reloaded);
    expect(reloaded.getQueryData(["documents"])).toEqual({ total: 3 });
    expect(reloaded.getQueryState(["documents"])?.isInvalidated).toBe(true);
  });

  it("restores nothing and saves nothing without a boot record", () => {
    vi.useFakeTimers();
    sessionStorage.setItem("apron:queries", JSON.stringify({ orgId: "o1", state: { queries: [], mutations: [] } }));
    const client = new QueryClient();
    persistQueries(client);
    sessionStorage.removeItem("apron:queries");
    client.setQueryData(["documents"], { total: 1 });
    vi.advanceTimersByTime(1000);
    expect(sessionStorage.getItem("apron:queries")).toBeNull();
  });
});

describe("tenant hold", () => {
  it("holds queries until membership is known, then lets them run", async () => {
    const client = new QueryClient();
    client.setQueryData(["documents"], { total: 3 });
    writeBoot({ orgId: "o1", orgName: "Harbor" });

    holdUntilTenantConfirmed();
    expect(onlineManager.isOnline()).toBe(false);
    await releaseTenantHold(client, false);

    expect(onlineManager.isOnline()).toBe(true);
    expect(client.getQueryData(["documents"])).toEqual({ total: 3 });
    expect(readBoot()).not.toBeNull();
  });

  it("drops the held work and the cache when the user lost the tenant", async () => {
    const client = new QueryClient();
    client.setQueryData(["documents"], { total: 3 });
    writeBoot({ orgId: "o1", orgName: "Harbor" });

    holdUntilTenantConfirmed();
    await releaseTenantHold(client, true);

    expect(onlineManager.isOnline()).toBe(true);
    expect(client.getQueryData(["documents"])).toBeUndefined();
    expect(readBoot()).toBeNull();
  });

  it("does nothing when no hold was taken", async () => {
    const client = new QueryClient();
    client.setQueryData(["documents"], { total: 3 });
    await releaseTenantHold(client, true);
    expect(client.getQueryData(["documents"])).toEqual({ total: 3 });
  });
});
