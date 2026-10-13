import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { render, screen } from "@testing-library/react"
import type { ReactNode } from "react"
import { describe, expect, it, vi } from "vitest"

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: Record<string, unknown>) => options,
  Link: ({ children, to, className }: { children: ReactNode; to: string; className?: string }) => (
    <a href={to} className={className}>
      {children}
    </a>
  ),
}))

import { Index } from "./index"

import "../styles.css"

describe("home route", () => {
  it("says what APRON does in its heading", () => {
    render(<Index />)

    expect(
      screen.getByRole("heading", { name: "Procurement negotiation, with a person approving every big step" }),
    ).toBeInTheDocument()
    expect(screen.getByText("APRON")).toBeInTheDocument()
  })

  // Google's OAuth verification requires the registered homepage to describe
  // the app, say what it does with a mailbox, and link its privacy policy.
  it("describes the app and links the privacy policy", () => {
    render(<Index />)

    expect(screen.getByRole("link", { name: "Privacy policy" })).toHaveAttribute(
      "href",
      "/privacy",
    )
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/sign-in")
    expect(document.body.textContent).toContain("procurement negotiation service")
    expect(document.body.textContent).toContain("It never sends mail from it.")
  })

  it("body uses black background token", () => {
    const backgroundColor = getComputedStyle(document.body).backgroundColor

    if (backgroundColor && backgroundColor !== "rgba(0, 0, 0, 0)") {
      expect(backgroundColor).toBe("rgb(0, 0, 0)")
    } else {
      const styles = readFileSync(
        resolve(process.cwd(), "src/styles.css"),
        "utf8",
      )

      expect(styles).toContain("--color-bg: #000")
    }
  })
})
