import { render, screen, within } from "@testing-library/react"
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

  // Google requires this affirmation verbatim in the privacy policy of any app
  // asking for a restricted scope. Losing it means the verification is rejected.
  it("carries the Google API Services User Data Policy limited use affirmation", () => {
    render(<Privacy />)

    expect(
      screen.getByRole("heading", { name: "Google user data" }),
    ).toBeInTheDocument()
    expect(document.body.textContent).toContain(
      "APRON's use and transfer to any other app of information received from Google APIs will adhere to the Google API Services User Data Policy, including the Limited Use requirements.",
    )
  })

  it("indexes every section beside the text, each link landing on its heading", () => {
    render(<Privacy />)

    const index = screen.getByRole("navigation", { name: "On this page" })
    const links = within(index).getAllByRole("link")
    expect(links.map((link) => link.textContent)).toEqual([
      "Information we collect",
      "How we use information",
      "Google user data",
      "Retention",
      "Sharing and subprocessors",
      "Security",
      "Customer and user choices",
      "Changes to this policy",
      "Contact",
    ])
    expect(links[2]).toHaveAttribute("href", "#google-user-data")
    expect(screen.getByRole("heading", { name: "Google user data" })).toHaveAttribute("id", "google-user-data")
  })
})
