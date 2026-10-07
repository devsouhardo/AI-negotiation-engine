import { afterEach, describe, expect, it, vi } from "vitest"

import { ApiError, createApiClient, isApiError, isNotFoundError } from "./client"

const baseUrl = "http://api.example.test"

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe("createApiClient", () => {
  it("attaches bearer token when getToken resolves", async () => {
    const fetchMock = vi.fn<typeof fetch>()
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ version: "0.1.0" })))
    vi.stubGlobal("fetch", fetchMock)
    const client = createApiClient({ baseUrl, getToken: () => Promise.resolve("t") })

    await client.GET("/version")

    const request = fetchMock.mock.calls[0]?.[0]
    expect(request).toBeInstanceOf(Request)
    if (!(request instanceof Request)) {
      throw new Error("expected fetch to receive a Request")
    }
    expect(request.headers.get("Authorization")).toBe("Bearer t")
  })

  it("omits authorization when getToken resolves null", async () => {
    const fetchMock = vi.fn<typeof fetch>()
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ version: "0.1.0" })))
    vi.stubGlobal("fetch", fetchMock)
    const client = createApiClient({ baseUrl, getToken: () => Promise.resolve(null) })

    await client.GET("/version")

    const request = fetchMock.mock.calls[0]?.[0]
    expect(request).toBeInstanceOf(Request)
    if (!(request instanceof Request)) {
      throw new Error("expected fetch to receive a Request")
    }
    expect(request.headers.has("Authorization")).toBe(false)
  })

  it("sets X-Request-Id header as uuid", async () => {
    const fetchMock = vi.fn<typeof fetch>()
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ version: "0.1.0" })))
    vi.stubGlobal("fetch", fetchMock)
    const client = createApiClient({ baseUrl, getToken: () => Promise.resolve(null) })

    await client.GET("/version")

    const request = fetchMock.mock.calls[0]?.[0]
    expect(request).toBeInstanceOf(Request)
    if (!(request instanceof Request)) {
      throw new Error("expected fetch to receive a Request")
    }
    expect(request.headers.get("X-Request-Id")).toMatch(/^[0-9a-f-]{36}$/)
  })

  it("throws ApiError with fields from problem details", async () => {
    const fetchMock = vi.fn<typeof fetch>()
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          type: "validation_error",
          title: "Unprocessable",
          status: 422,
          detail: "x",
          instance: "req-1",
          errors: [{ loc: ["body", "field"], msg: "required", type: "missing" }],
        }),
        {
          status: 422,
          headers: { "content-type": "application/problem+json" },
        },
      ),
    )
    vi.stubGlobal("fetch", fetchMock)
    const client = createApiClient({ baseUrl, getToken: () => Promise.resolve(null) })

    try {
      await client.GET("/version")
      throw new Error("expected ApiError")
    } catch (error) {
      expect(isApiError(error)).toBe(true)
      if (!isApiError(error)) {
        throw new Error("expected ApiError")
      }
      expect(error).toBeInstanceOf(ApiError)
      expect(error.status).toBe(422)
      expect(error.type).toBe("validation_error")
      expect(error.errors).toHaveLength(1)
    }
  })

  it("throws ApiError about:blank for non-json error body", async () => {
    const fetchMock = vi.fn<typeof fetch>()
    fetchMock.mockResolvedValue(
      new Response("<html>bad gateway</html>", {
        status: 502,
        statusText: "Bad Gateway",
        headers: { "content-type": "text/html" },
      }),
    )
    vi.stubGlobal("fetch", fetchMock)
    const client = createApiClient({ baseUrl, getToken: () => Promise.resolve(null) })

    try {
      await client.GET("/version")
      throw new Error("expected ApiError")
    } catch (error) {
      expect(isApiError(error)).toBe(true)
      if (!isApiError(error)) {
        throw new Error("expected ApiError")
      }
      expect(error.type).toBe("about:blank")
      expect(error.status).toBe(502)
    }
  })

  it("wraps network failure as ApiError status 0", async () => {
    const fetchMock = vi.fn<typeof fetch>()
    fetchMock.mockRejectedValue(new Error("offline"))
    vi.stubGlobal("fetch", fetchMock)
    const client = createApiClient({ baseUrl, getToken: () => Promise.resolve(null) })

    try {
      await client.GET("/version")
      throw new Error("expected ApiError")
    } catch (error) {
      expect(isApiError(error)).toBe(true)
      if (!isApiError(error)) {
        throw new Error("expected ApiError")
      }
      expect(error.status).toBe(0)
      expect(error.type).toBe("network_error")
    }
  })

  it("returns typed data on 200", async () => {
    const fetchMock = vi.fn<typeof fetch>()
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ version: "0.1.0" })))
    vi.stubGlobal("fetch", fetchMock)
    const client = createApiClient({ baseUrl, getToken: () => Promise.resolve(null) })

    const { data } = await client.GET("/version")

    if (!data) {
      throw new Error("expected response data")
    }
    expect(typeof data.version).toBe("string")
  })

  it("a problem body maps to detail", async () => {
    const fetchMock = vi.fn<typeof fetch>()
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          type: "not_found",
          title: "Not found",
          status: 404,
          detail: "Negotiation 123 was not found",
        }),
        {
          status: 404,
          headers: { "content-type": "application/problem+json" },
        },
      ),
    )
    vi.stubGlobal("fetch", fetchMock)
    const client = createApiClient({ baseUrl, getToken: () => Promise.resolve(null) })

    try {
      await client.GET("/version")
      throw new Error("expected ApiError")
    } catch (error) {
      expect(isApiError(error)).toBe(true)
      if (!isApiError(error)) {
        throw new Error("expected ApiError")
      }
      expect(error.message).toBe("Negotiation 123 was not found")
      expect(error.status).toBe(404)
      expect(error.type).toBe("not_found")
      expect(error.title).toBe("Not found")
    }
  })

  it("a problem without detail falls back to title", async () => {
    const fetchMock = vi.fn<typeof fetch>()
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          type: "validation_error",
          title: "Validation error",
          status: 422,
          errors: [
            {
              loc: ["path", "supplier_id"],
              msg: "Input should be a valid UUID",
              type: "uuid_parsing",
            },
          ],
        }),
        {
          status: 422,
          headers: { "content-type": "application/problem+json" },
        },
      ),
    )
    vi.stubGlobal("fetch", fetchMock)
    const client = createApiClient({ baseUrl, getToken: () => Promise.resolve(null) })

    try {
      await client.GET("/version")
      throw new Error("expected ApiError")
    } catch (error) {
      expect(isApiError(error)).toBe(true)
      if (!isApiError(error)) {
        throw new Error("expected ApiError")
      }
      expect(error.message).toBe("Validation error")
    }
  })
})

describe("isNotFoundError", () => {
  it("recognizes 404 not_found and about:blank, but not feature_disabled", () => {
    expect(isNotFoundError(new ApiError(404, "not_found", "Not found", undefined, undefined, undefined))).toBe(true)
    expect(isNotFoundError(new ApiError(404, "about:blank", "Not found", undefined, undefined, undefined))).toBe(true)
    expect(isNotFoundError(new ApiError(404, "feature_disabled", "Feature disabled", undefined, undefined, undefined))).toBe(false)
  })

  it("recognizes 422 where all errors are on the path", () => {
    expect(
      isNotFoundError(
        new ApiError(422, "validation_error", "Validation error", undefined, undefined, [
          { loc: ["path", "supplier_id"], msg: "Input should be a valid UUID", type: "uuid_parsing" },
        ]),
      ),
    ).toBe(true)
  })

  it("rejects 422 with body or query errors, or no errors", () => {
    expect(
      isNotFoundError(
        new ApiError(422, "validation_error", "Validation error", undefined, undefined, [
          { loc: ["body", "name"], msg: "Field required", type: "missing" },
        ]),
      ),
    ).toBe(false)
    expect(
      isNotFoundError(
        new ApiError(422, "validation_error", "Validation error", undefined, undefined, [
          { loc: ["query", "rfq_id"], msg: "Input should be a valid UUID", type: "uuid_parsing" },
        ]),
      ),
    ).toBe(false)
    expect(
      isNotFoundError(
        new ApiError(422, "validation_error", "Validation error", undefined, undefined, []),
      ),
    ).toBe(false)
    expect(
      isNotFoundError(
        new ApiError(422, "validation_error", "Validation error", undefined, undefined, undefined),
      ),
    ).toBe(false)
  })

  it("rejects other status codes and non-ApiError values", () => {
    expect(isNotFoundError(new ApiError(403, "forbidden", "Forbidden", undefined, undefined, undefined))).toBe(false)
    expect(isNotFoundError(new ApiError(500, "internal", "Internal server error", undefined, undefined, undefined))).toBe(false)
    expect(isNotFoundError(new ApiError(0, "network_error", "Network error", undefined, undefined, undefined))).toBe(false)
    expect(isNotFoundError(new Error("Not found"))).toBe(false)
    expect(isNotFoundError(null)).toBe(false)
  })
})
