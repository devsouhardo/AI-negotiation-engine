import { useState } from "react";
import type { ReactNode } from "react";
import { useNavigate } from "@tanstack/react-router";

import { authClient, authErrorMessage } from "@/lib/auth";

const NAV = [
  {
    group: "Work",
    links: [
      ["Overview", "/"],
      ["Opportunities", "/opportunities"],
      ["Quote comparison", "/compare"],
      ["Negotiations", "/negotiations"],
      ["Approvals", "/approvals"],
      ["Review queue", "/review"],
    ],
  },
  {
    group: "Ledger",
    links: [
      ["Suppliers", "/suppliers"],
      ["Items", "/items"],
      ["Contracts", "/contracts"],
      ["Documents", "/documents"],
      ["Savings", "/savings"],
    ],
  },
  {
    group: "Control",
    links: [
      ["Policy", "/policy"],
      ["AI activity", "/activity"],
      ["Weekly digest", "/digest"],
      ["Mailboxes", "/setup/mailboxes"],
      ["Setup", "/setup"],
    ],
  },
] as const;

export function AppShell({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const session = authClient.useSession();
  const activeOrganization = authClient.useActiveOrganization();
  const organizations = authClient.useListOrganizations();
  const [menuOpen, setMenuOpen] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const [organizationMenuOpen, setOrganizationMenuOpen] = useState(false);
  const [organizationError, setOrganizationError] = useState<string | null>(
    null,
  );

  const activeName = activeOrganization.data?.name ?? "No organization";

  async function setActiveOrganization(organizationId: string): Promise<void> {
    setOrganizationError(null);
    try {
      const response = await authClient.organization.setActive({
        organizationId,
      });
      if (response.error) {
        setOrganizationError(
          authErrorMessage(response.error, "Unable to switch organization"),
        );
      }
    } catch (error) {
      setOrganizationError(
        authErrorMessage(error, "Unable to switch organization"),
      );
    }
  }

  async function signOut(): Promise<void> {
    await authClient.signOut();
    await navigate({ to: "/sign-in", replace: true });
  }

  return (
    <div
      data-testid="app-shell"
      className="flex min-h-screen flex-col bg-bg text-fg md:flex-row"
    >
      {/* Below md the sidebar collapses behind the header's Menu button and
          opens as a full-width panel over the page (#504). */}
      <aside
        id="app-sidebar"
        data-testid="app-sidebar"
        className={`${
          navOpen
            ? "fixed inset-x-0 bottom-0 top-12 z-20 overflow-y-auto bg-bg"
            : "hidden"
        } p-4 md:static md:block md:w-56 md:shrink-0 md:overflow-visible md:border-r md:border-line`}
      >
        <div className="mb-8 hidden md:block">
          <p className="font-mono text-xs">APRON</p>
          <p className="mt-1 truncate text-xs text-mut">{activeName}</p>
        </div>
        <nav aria-label="Primary navigation" className="space-y-5">
          {NAV.map((section) => (
            <div key={section.group}>
              <p className="mb-2 text-[10px] uppercase tracking-wider text-dim">
                {section.group}
              </p>
              <div className="grid gap-1">
                {section.links.map(([label, href]) => (
                  <a
                    key={href}
                    href={href}
                    className="px-2 py-1 text-xs text-mut hover:text-fg focus:text-fg"
                    onClick={() => {
                      setNavOpen(false);
                    }}
                  >
                    {label}
                  </a>
                ))}
              </div>
            </div>
          ))}
        </nav>
      </aside>
      <div className="min-w-0 flex-1">
        <header className="flex h-12 items-center gap-4 border-b border-line px-4 md:h-auto md:min-h-12 md:items-start md:py-3">
          <button
            type="button"
            aria-expanded={navOpen}
            aria-controls="app-sidebar"
            className="border border-line px-2 py-1 text-xs md:hidden"
            onClick={() => {
              setNavOpen((open) => !open);
            }}
          >
            {navOpen ? "Close" : "Menu"}
          </button>
          <p className="font-mono text-xs md:hidden">APRON</p>
          <div className="relative ml-auto min-w-0">
            <button
              type="button"
              data-testid="org-name"
              aria-expanded={organizationMenuOpen}
              className="max-w-full truncate text-xs text-mut hover:text-fg"
              onClick={() => {
                setOrganizationMenuOpen((open) => !open);
              }}
            >
              {activeName}
            </button>
            {organizationMenuOpen ? (
              <div className="absolute right-0 z-10 mt-2 w-56 border border-line bg-sur p-2">
                <p className="mb-2 text-[10px] uppercase tracking-wider text-dim">
                  Switch organization
                </p>
                <div className="grid gap-1">
                  {(organizations.data ?? []).map((organization) => (
                    <button
                      key={organization.id}
                      type="button"
                      className="px-2 py-1 text-left text-xs text-fg hover:bg-line"
                      onClick={() =>
                        void setActiveOrganization(organization.id)
                      }
                    >
                      {organization.name}
                    </button>
                  ))}
                </div>
                {organizationError ? (
                  <p className="mt-2 text-xs text-bad">{organizationError}</p>
                ) : null}
              </div>
            ) : null}
          </div>
          <div className="relative min-w-0 shrink-0">
            <button
              type="button"
              data-testid="user-menu"
              aria-expanded={menuOpen}
              className="max-w-full truncate text-xs text-mut hover:text-fg"
              onClick={() => {
                setMenuOpen((open) => !open);
              }}
            >
              {session.data?.user.name ?? "Account"}
            </button>
            {menuOpen ? (
              <div
                role="menu"
                className="absolute right-0 z-10 mt-2 w-32 border border-line bg-sur p-1"
              >
                <button
                  type="button"
                  role="menuitem"
                  className="w-full px-2 py-1 text-left text-xs hover:bg-line"
                  onClick={() => void signOut()}
                >
                  Sign out
                </button>
              </div>
            ) : null}
          </div>
        </header>
        <main className="min-w-0 p-4">{children}</main>
      </div>
    </div>
  );
}
