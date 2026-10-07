import { QueryObserver } from "@tanstack/react-query"
import { describe, expect, it, vi } from "vitest"

import { ApiError } from "@/api/client"

import { queryClient, shouldRetryQuery } from "./query"

describe("query client", () => {
  it("query client disables refetch on focus", () => {
    expect(queryClient.getDefaultOptions().queries?.refetchOnWindowFocus).toBe(false)
  })

  it("a 404 is not retried", async () => {
    const error404 = new ApiError(404, "not_found", "Not found", undefined, undefined, undefined)
    expect(shouldRetryQuery(0, error404)).toBe(false)

    const queryKey = ["test-404", crypto.randomUUID()]
    const queryFn = vi.fn().mockRejectedValue(error404)
    const observer = new QueryObserver(queryClient, {
      queryKey,
      queryFn,
    })
    const unsubscribe = observer.subscribe(() => {})
    await vi.waitFor(() => {
      expect(observer.getCurrentResult().status).toBe("error")
    })
    expect(queryFn).toHaveBeenCalledTimes(1)
    unsubscribe()
    queryClient.removeQueries({ queryKey })
  })

  it("4xx are never retried, 5xx and network errors are retried once", () => {
    expect(shouldRetryQuery(0, new ApiError(400, "bad_request", "Bad Request", undefined, undefined, undefined))).toBe(false)
    expect(shouldRetryQuery(0, new ApiError(401, "unauthorized", "Unauthorized", undefined, undefined, undefined))).toBe(false)
    expect(shouldRetryQuery(0, new ApiError(403, "forbidden", "Forbidden", undefined, undefined, undefined))).toBe(false)
    expect(shouldRetryQuery(0, new ApiError(422, "validation_error", "Validation error", undefined, undefined, undefined))).toBe(false)
    expect(shouldRetryQuery(0, new ApiError(429, "too_many_requests", "Too Many Requests", undefined, undefined, undefined))).toBe(false)

    expect(shouldRetryQuery(0, new ApiError(500, "server_error", "Internal Server Error", undefined, undefined, undefined))).toBe(true)
    expect(shouldRetryQuery(1, new ApiError(500, "server_error", "Internal Server Error", undefined, undefined, undefined))).toBe(false)

    expect(shouldRetryQuery(0, new ApiError(0, "network_error", "Network error", undefined, undefined, undefined))).toBe(true)
    expect(shouldRetryQuery(1, new ApiError(0, "network_error", "Network error", undefined, undefined, undefined))).toBe(false)

    expect(shouldRetryQuery(0, new Error("x"))).toBe(true)
    expect(shouldRetryQuery(1, new Error("x"))).toBe(false)
  })
})
