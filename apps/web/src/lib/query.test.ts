import { describe, expect, it } from "vitest"

import { queryClient } from "./query"

describe("query client", () => {
  it("query client disables refetch on focus", () => {
    expect(queryClient.getDefaultOptions().queries?.refetchOnWindowFocus).toBe(false)
  })
})
