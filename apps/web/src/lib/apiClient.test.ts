import { beforeEach, describe, expect, it, vi } from "vitest";

const auth = vi.hoisted(() => {
  const listeners: Array<() => void> = [];
  return {
    listeners,
    client: {
      token: vi.fn(),
      $store: {
        listen: (_signal: string, listener: () => void) =>
          listeners.push(listener),
      },
    },
  };
});

vi.mock("./auth", () => ({ authClient: auth.client }));
vi.mock("./authRedirect", () => ({ handleUnauthorized: vi.fn() }));

import { resetSessionToken, sessionToken } from "./apiClient";

function jwt(expiresInSeconds: number, org: string): string {
  const payload = btoa(
    JSON.stringify({
      exp: Math.floor(Date.now() / 1000) + expiresInSeconds,
      org,
    }),
  );
  return `h.${payload.replace(/=+$/, "")}.s`;
}

describe("sessionToken", () => {
  beforeEach(() => {
    auth.client.token.mockReset();
    for (const listener of auth.listeners) listener();
  });

  it("mints once for concurrent requests and reuses the token until it nears expiry", async () => {
    const token = jwt(600, "harbor");
    auth.client.token.mockResolvedValue({ data: { token } });

    const tokens = await Promise.all([
      sessionToken(),
      sessionToken(),
      sessionToken(),
    ]);
    await sessionToken();

    expect(tokens).toEqual([token, token, token]);
    expect(auth.client.token).toHaveBeenCalledTimes(1);
  });

  it("mints again once the cached token is within 30 s of expiry", async () => {
    auth.client.token.mockResolvedValueOnce({
      data: { token: jwt(20, "harbor") },
    });
    auth.client.token.mockResolvedValueOnce({
      data: { token: jwt(600, "harbor") },
    });

    await sessionToken();
    await sessionToken();

    expect(auth.client.token).toHaveBeenCalledTimes(2);
  });

  it("drops the cached token when the session changes, so an organization switch gets its own claims", async () => {
    const nordic = jwt(600, "nordic");
    auth.client.token.mockResolvedValueOnce({
      data: { token: jwt(600, "harbor") },
    });
    auth.client.token.mockResolvedValueOnce({ data: { token: nordic } });

    await sessionToken();
    for (const listener of auth.listeners) listener();

    expect(await sessionToken()).toBe(nordic);
  });

  it("resetSessionToken drops the cached token synchronously, before Better Auth's delayed session signal", async () => {
    const harbor = jwt(600, "harbor");
    const nordic = jwt(600, "nordic");
    auth.client.token.mockResolvedValueOnce({
      data: { token: harbor },
    });
    auth.client.token.mockResolvedValueOnce({ data: { token: nordic } });

    expect(await sessionToken()).toBe(harbor);
    resetSessionToken();
    expect(await sessionToken()).toBe(nordic);
    expect(auth.client.token).toHaveBeenCalledTimes(2);

    resetSessionToken();
    let resolveLateHarbor!: (value: { data: { token: string } }) => void;
    const lateHarborPromise = new Promise<{ data: { token: string } }>(
      (resolve) => {
        resolveLateHarbor = resolve;
      },
    );
    auth.client.token.mockReturnValueOnce(lateHarborPromise);
    const inFlight = sessionToken();
    resetSessionToken();
    resolveLateHarbor({ data: { token: harbor } });
    await inFlight;

    const freshNordic = jwt(600, "nordic-2");
    auth.client.token.mockResolvedValueOnce({ data: { token: freshNordic } });
    expect(await sessionToken()).toBe(freshNordic);
  });
});
