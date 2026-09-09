import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import { Privacy } from "./privacy"

describe("privacy route", () => {
  it("renders the policy from docs/legal/privacy-policy.md", () => {
    render(<Privacy />)

    expect(
      screen.getByRole("heading", { name: "APRON Privacy Policy" }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole("heading", { name: "Sharing and subprocessors" }),
    ).toBeInTheDocument()
    // link rendered as its text, without the repo-relative target
    expect(screen.getByText(/subprocessors documentation\./)).toBeInTheDocument()
    expect(document.body.textContent).not.toContain("](")
  })
})
