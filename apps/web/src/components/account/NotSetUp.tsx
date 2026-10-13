import { useQueryClient } from "@tanstack/react-query";
import type { ReactElement } from "react";

import { authButtonClass, AuthPage } from "@/components/AuthPage";
import { SignOutButton } from "@/components/SignOutButton";

/**
 * A member (not the owner) of an organization whose tenant is not set up yet. Reload asks the
 * tenant gate again (its "tenant-status" query) instead of reloading the whole app.
 */
export function NotSetUp({ organizationName }: { organizationName?: string | undefined }): ReactElement {
  const queryClient = useQueryClient();

  return (
    <div data-testid="tenant-not-set-up">
      <AuthPage
        title={organizationName ? `${organizationName} is not set up yet` : "Your organization is not set up yet"}
        intro="Its owner chooses the currency and data region first. Ask them to finish, then reload."
        footer={<SignOutButton />}
      >
        <button
          type="button"
          className={authButtonClass("secondary")}
          onClick={() => void queryClient.invalidateQueries({ queryKey: ["tenant-status"] })}
        >
          Reload
        </button>
      </AuthPage>
    </div>
  );
}
