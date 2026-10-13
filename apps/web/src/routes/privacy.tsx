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

/** "Google user data" -> "google-user-data": the anchor the section index links to. */
const sectionId = (heading: string) =>
  heading
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");

function blocks(md: string) {
  return md
    .split(/\n{2,}/)
    .map((b) => b.trim())
    .filter(Boolean);
}

const BLOCKS = blocks(policy);
const SECTIONS = BLOCKS.filter((b) => b.startsWith("## ")).map((b) => plain(b.slice(3)));

// The published policy, word for word, with a section index beside a readable measure.
export function Privacy() {
  useEffect(() => {
    document.title = "Privacy policy · APRON";
  }, []);

  return (
    <main className="mx-auto max-w-[900px] px-4 py-12 text-[13px] leading-relaxed md:grid md:grid-cols-[200px_minmax(0,1fr)] md:gap-10">
      <nav aria-label="On this page" className="mb-8 text-xs md:sticky md:top-12 md:mb-0 md:self-start">
        <p className="mb-[26px] font-mono font-bold tracking-[0.12em]">APRON</p>
        <p className="mb-1.5 text-dim">On this page</p>
        <ul>
          {SECTIONS.map((heading) => (
            <li key={heading}>
              <a className="block py-[3px] text-mut hover:text-fg" href={`#${sectionId(heading)}`}>
                {heading}
              </a>
            </li>
          ))}
        </ul>
      </nav>
      <article className="max-w-[68ch]">
        {BLOCKS.map((b, i) => {
          if (b.startsWith("# ")) {
            return (
              <h1 key={i} className="text-[22px] font-semibold">
                {plain(b.slice(2))}
              </h1>
            );
          }
          if (b.startsWith("## ")) {
            const heading = plain(b.slice(3));
            return (
              <h2 key={i} id={sectionId(heading)} className="mt-[22px] scroll-mt-12 text-sm font-semibold">
                {heading}
              </h2>
            );
          }
          if (b.startsWith("- ")) {
            return (
              <ul key={i} className="mt-1.5 list-disc pl-[18px] text-mut">
                {b.split(/\n- /).map((li, j) => (
                  <li key={j}>{plain(li.replace(/^- /, ""))}</li>
                ))}
              </ul>
            );
          }
          return (
            <p key={i} className={b.startsWith("Effective ") ? "mt-0.5 mb-4 text-xs text-dim" : "mt-1.5 text-mut"}>
              {plain(b)}
            </p>
          );
        })}
      </article>
    </main>
  );
}
