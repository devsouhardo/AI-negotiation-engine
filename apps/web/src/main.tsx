import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { RouterProvider } from "@tanstack/react-router"

import { authClient } from "./lib/auth"
import { sessionToken } from "./lib/apiClient"
import { clearBoot, holdUntilTenantConfirmed, persistQueries, readBoot } from "./lib/bootCache"
import { queryClient } from "./lib/query"
import { router } from "./router"
import "./styles.css"

const rootElement = document.getElementById("root")

if (!rootElement) {
  throw new Error("Root element not found")
}

// A reload paints the last tenant's data at once; any session change forgets it (#770).
// Better Auth's $store.listen subscribes, so it calls back once at registration: skip that one.
persistQueries(queryClient)
if (readBoot() !== null) {
  // Paint cached data now; send nothing until the gate confirms the tenant. The JWT mint is
  // not tenant data, so warm it in parallel with get-session and the organization.
  holdUntilTenantConfirmed()
  void sessionToken().catch(() => undefined)
}
let registering = true
authClient.$store.listen("$sessionSignal", () => {
  if (registering) return
  clearBoot()
})
registering = false

createRoot(rootElement).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
)
