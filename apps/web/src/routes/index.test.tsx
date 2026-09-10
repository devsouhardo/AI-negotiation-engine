import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import { Index } from "./index"

import "../styles.css"

describe("home route", () => {
  it("renders APRON heading", () => {
    render(<Index />)

    expect(screen.getByRole("heading", { name: "APRON" })).toBeInTheDocument()
  })

  // Google's OAuth verification requires the registered homepage to describe
  // the app and link its privacy policy.
  it("describes the app and links the privacy policy", () => {
    render(<Index />)

    expect(screen.getByRole("link", { name: "Privacy policy" })).toHaveAttribute(
      "href",
      "/privacy",
    )
    expect(document.body.textContent).toContain("procurement negotiation service")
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
