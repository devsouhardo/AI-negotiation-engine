import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode, RefObject } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate } from "@tanstack/react-router";

import { resetSessionToken } from "@/lib/apiClient";
import { authClient, authErrorMessage } from "@/lib/auth";
import { readBoot } from "@/lib/bootCache";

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

function useDismiss<T extends HTMLElement>(
  open: boolean,
  close: () => void,
  ref: RefObject<T | null>,
  toggle: RefObject<HTMLButtonElement | null>,
): void {
  useEffect(() => {
    if (!open) return;
    function onPointerDown(event: PointerEvent) {
      if (ref.current && !ref.current.contains(event.target as Node)) {
        close();
      }
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        close();
        toggle.current?.focus();
      }
    }
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open, close, ref, toggle]);
}

export function AppShell({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const session = authClient.useSession();
  const activeOrganization = authClient.useActiveOrganization();
  const organizations = authClient.useListOrganizations();
  const [menuOpen, setMenuOpen] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const [organizationMenuOpen, setOrganizationMenuOpen] = useState(false);
  const [organizationError, setOrganizationError] = useState<string | null>(
    null,
  );
  const user = session.data?.user;
  const rawName: string | null | undefined = user?.name;
  const accountLabel = rawName?.trim() || user?.email || "Account";

  const mainRef = useRef<HTMLElement>(null);
  const organizationMenuRef = useRef<HTMLDivElement>(null);
  const organizationToggleRef = useRef<HTMLButtonElement>(null);
  const userMenuRef = useRef<HTMLDivElement>(null);
  const userToggleRef = useRef<HTMLButtonElement>(null);

  const closeOrganizationMenu = useCallback(() => {
    setOrganizationMenuOpen(false);
  }, []);
  const closeUserMenu = useCallback(() => {
    setMenuOpen(false);
  }, []);

  useDismiss(
    organizationMenuOpen,
    closeOrganizationMenu,
    organizationMenuRef,
    organizationToggleRef,
  );
  useDismiss(menuOpen, closeUserMenu, userMenuRef, userToggleRef);

  const pathname = useLocation({ select: (location) => location.pathname });
  const previousPathname = useRef(pathname);

  useEffect(() => {
    if (previousPathname.current === pathname) return;
    previousPathname.current = pathname;
    const timer = setTimeout(() => {
      const main = mainRef.current;
      if (!main) return;
      const heading = main.querySelector<HTMLElement>("h1");
      if (heading) {
        if (!heading.hasAttribute("tabindex")) {
          heading.setAttribute("tabindex", "-1");
        }
        heading.focus();
      } else {
        main.focus();
      }
    }, 0);
    return () => {
      clearTimeout(timer);
    };
  }, [pathname]);

  // While a reload revalidates the session, the boot record names the organization (#770).
  const boot = activeOrganization.data ? null : readBoot();
  const activeName = activeOrganization.data?.name ?? boot?.orgName ?? "No organization";
  const activeId = activeOrganization.data?.id ?? boot?.orgId ?? null;

  async function setActiveOrganization(organizationId: string): Promise<void> {
    if (organizationId === activeId) {
      setOrganizationMenuOpen(false);
      return;
    }
    setOrganizationError(null);
    try {
      const response = await authClient.organization.setActive({
        organizationId,
      });
      if (response.error) {
        setOrganizationError(
          authErrorMessage(response.error, "Unable to switch organization"),
        );
        return;
      }
      resetSessionToken();
      await queryClient.cancelQueries();
      queryClient.clear();
      setOrganizationMenuOpen(false);
      setNavOpen(false);
      await navigate({ to: "/" });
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
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-30 focus:border focus:border-fg focus:bg-bg focus:px-3 focus:py-2 focus:text-xs focus:text-fg"
        onClick={(event) => {
          event.preventDefault();
          mainRef.current?.focus();
        }}
      >
        Skip to content
      </a>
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
                  <Link
                    key={href}
                    to={href}
                    activeOptions={{
                      exact: href === "/" || href === "/setup",
                      includeSearch: false,
                    }}
                    activeProps={{
                      "aria-current": "page",
                      className: "bg-sur2 text-fg",
                    }}
                    inactiveProps={{ className: "text-mut" }}
                    className="px-2 py-1 text-xs hover:text-fg focus:text-fg"
                    onClick={() => {
                      setNavOpen(false);
                    }}
                  >
                    {label}
                  </Link>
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
          <div ref={organizationMenuRef} className="relative ml-auto min-w-0">
            <button
              ref={organizationToggleRef}
              type="button"
              data-testid="org-name"
              aria-haspopup="true"
              aria-expanded={organizationMenuOpen}
              className="max-w-full truncate text-xs text-mut hover:text-fg"
              onClick={() => {
                setOrganizationMenuOpen((open) => !open);
                setMenuOpen(false);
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
                  {(organizations.data ?? []).map((organization) => {
                    const isActive = organization.id === activeId;
                    return (
                      <button
                        key={organization.id}
                        type="button"
                        aria-current={isActive ? "true" : undefined}
                        className={`px-2 py-1 text-left text-xs hover:bg-line ${
                          isActive
                            ? "font-semibold text-fg"
                            : "text-mut hover:text-fg"
                        }`}
                        onClick={() =>
                          void setActiveOrganization(organization.id)
                        }
                      >
                        {organization.name}
                        {isActive ? (
                          <span className="ml-2 text-dim">Active</span>
                        ) : null}
                      </button>
                    );
                  })}
                </div>
                {organizationError ? (
                  <p className="mt-2 text-xs text-bad">{organizationError}</p>
                ) : null}
              </div>
            ) : null}
          </div>
          <div ref={userMenuRef} className="relative min-w-0 shrink-0">
            <button
              ref={userToggleRef}
              type="button"
              data-testid="user-menu"
              aria-label={`Account menu: ${accountLabel}`}
              aria-haspopup="true"
              aria-expanded={menuOpen}
              className="max-w-full truncate text-xs text-mut hover:text-fg"
              onClick={() => {
                setMenuOpen((open) => !open);
                setOrganizationMenuOpen(false);
              }}
            >
              {accountLabel}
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
        <main
          key={activeId ?? "none"}
          id="main-content"
          ref={mainRef}
          tabIndex={-1}
          className="min-w-0 p-4 outline-none"
        >
          {children}
        </main>
      </div>
    </div>
  );
}
