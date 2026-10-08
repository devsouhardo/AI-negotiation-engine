import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import { NotFoundState } from "./NotFoundState"

describe("NotFoundState", () => {
  it("renders a not-found heading, a sentence and a link back to the list", () => {
    render(
      <NotFoundState
        noun="supplier"
        backHref="/suppliers"
        backLabel="Back to suppliers"
      />,
    )

    const alert = screen.getByRole("alert")
    expect(alert).toHaveTextContent(/^Not found$/)
    expect(screen.getByRole("heading", { name: "Not found" })).toBeInTheDocument()
    const link = screen.getByRole("link", { name: "Back to suppliers" })
    expect(link).toHaveAttribute("href", "/suppliers")
    expect(
      screen.getByText("This supplier does not exist or is not in your workspace."),
    ).toBeInTheDocument()
    expect(document.body.textContent).not.toContain(String.fromCharCode(0x2014))
  })
})
