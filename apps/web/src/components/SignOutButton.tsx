import { useNavigate } from "@tanstack/react-router";

import { authClient } from "@/lib/auth";

export function SignOutButton({ className }: { className?: string }) {
  const navigate = useNavigate();

  async function handleSignOut(): Promise<void> {
    await authClient.signOut();
    await navigate({ to: "/sign-in", replace: true });
  }

  return (
    <button
      type="button"
      className={
        className ??
        "border border-fg px-3 py-2 text-xs text-fg hover:bg-fg hover:text-bg"
      }
      onClick={() => {
        void handleSignOut();
      }}
    >
      Sign out
    </button>
  );
}
