import { useEffect } from "react";
import { createFileRoute } from "@tanstack/react-router";

import policy from "../../../../docs/legal/privacy-policy.md?raw";

export const Route = createFileRoute("/privacy")({
  component: Privacy,
});

// docs/legal/privacy-policy.md is the single source of the policy text. It uses
// only headings, bullets and paragraphs, so a few lines of parsing beat a
// markdown dependency. Repo-relative links are shown as plain text.
const plain = (s: string) => s.replace(/\[([^\]]+)\]\([^)]+\)/g, "$1");

function blocks(md: string) {
  return md
    .split(/\n{2,}/)
    .map((b) => b.trim())
    .filter(Boolean);
}

export function Privacy() {
  useEffect(() => {
    document.title = "Privacy policy · APRON";
  }, []);

  return (
    <main className="mx-auto max-w-2xl p-4 text-sm leading-relaxed">
      {blocks(policy).map((b, i) => {
        if (b.startsWith("# ")) {
          return (
            <h1 key={i} className="text-base font-semibold">
              {plain(b.slice(2))}
            </h1>
          );
        }
        if (b.startsWith("## ")) {
          return (
            <h2 key={i} className="mt-5 font-semibold">
              {plain(b.slice(3))}
            </h2>
          );
        }
        if (b.startsWith("- ")) {
          return (
            <ul key={i} className="mt-2 list-disc pl-5">
              {b.split(/\n- /).map((li, j) => (
                <li key={j}>{plain(li.replace(/^- /, ""))}</li>
              ))}
            </ul>
          );
        }
        return (
          <p key={i} className="mt-2 text-mut">
            {plain(b)}
          </p>
        );
      })}
    </main>
  );
}
