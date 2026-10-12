import { useNavigate } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { authLinkClass } from "@/components/AuthPage";
import { authClient } from "@/lib/auth";

/**
 * Signs out and opens sign-in; with `invitation` the sign-in page keeps it, so a person on the
 * wrong account can switch and accept. Looks like a footer link unless given a className.
 */
export function SignOutButton({
  className = authLinkClass,
  children = "Sign out",
  invitation,
}: {
  className?: string;
  children?: ReactNode;
  invitation?: string | undefined;
}) {
  const navigate = useNavigate();

  async function handleSignOut(): Promise<void> {
    await authClient.signOut();
    await navigate({
      to: "/sign-in",
      search: invitation === undefined ? {} : { invitation },
      replace: true,
    });
  }

  return (
    <button
      type="button"
      className={className}
      onClick={() => {
        void handleSignOut();
      }}
    >
      {children}
    </button>
  );
}
