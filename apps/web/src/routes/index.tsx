import { createFileRoute } from "@tanstack/react-router"

export const Route = createFileRoute("/")({
  component: Index,
})

// This is the homepage URL registered on the Google OAuth consent screen, so it
// has to be readable signed out, say what the app does, and link the privacy
// policy. If `/` later becomes the signed-in dashboard, move the public copy to
// its own route and repoint the consent screen there.
export function Index() {
  return (
    <main className="mx-auto max-w-2xl p-4 text-sm leading-relaxed">
      <h1 className="text-base font-semibold">APRON</h1>
      <p className="mt-2 text-mut">
        APRON is a procurement negotiation service operated by Ledgercross. It
        collects supplier quotes from the documents a buyer uploads and from the
        mailbox folder a buyer connects, extracts structured pricing facts,
        compares them under the buyer&apos;s own rules, and routes every
        high-impact action to a named human approver.
      </p>
      <p className="mt-2 text-mut">
        A connected mailbox is read only. APRON reads the folder the buyer
        chooses, never sends mail from it, and uses what it reads only to
        produce that buyer&apos;s own procurement records.
      </p>
      <nav className="mt-5 flex gap-4 text-xs">
        <a className="underline" href="/privacy">
          Privacy policy
        </a>
        <a className="underline" href="/sign-in">
          Sign in
        </a>
      </nav>
    </main>
  )
}
