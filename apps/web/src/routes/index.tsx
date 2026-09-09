import { createFileRoute } from "@tanstack/react-router"

export const Route = createFileRoute("/")({
  component: Index,
})

export function Index() {
  return <h1 className="p-4 text-sm font-mono">APRON</h1>
}
