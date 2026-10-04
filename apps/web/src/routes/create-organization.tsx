import { useState } from "react";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";

import { AuthError, AuthField, AuthPage } from "@/components/AuthPage";
import { authClient, authErrorMessage } from "@/lib/auth";

export const Route = createFileRoute("/create-organization")({
  component: CreateOrganization,
});

function slugFromName(name: string): string {
  const slug = name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return slug || "organization";
}

export function CreateOrganization() {
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function submit(): Promise<void> {
    setError(null);
    setIsSubmitting(true);
    try {
      const response = await authClient.organization.create({
        name,
        slug: slugFromName(name),
      });
      if (response.error) {
        setError(
          authErrorMessage(response.error, "Unable to create organization"),
        );
        return;
      }
      // Make the new organization the active one explicitly: the session cookie cache can still carry
      // the old (empty) active organization, and /provision provisions whatever is active.
      const active = await authClient.organization.setActive({
        organizationId: response.data.id,
      });
      if (active.error) {
        setError(
          authErrorMessage(active.error, "Unable to open the new organization"),
        );
        return;
      }
      const session = await authClient.getSession();
      if (session.data) authClient.hydrateSession(session.data);
      await navigate({ to: "/provision" });
    } catch (submitError) {
      setError(authErrorMessage(submitError, "Unable to create organization"));
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthPage
      title="Create organization"
      footer={
        <Link className="text-fg underline" to="/sign-in">
          Return to sign in
        </Link>
      }
    >
      <form
        className="grid gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <AuthField
          label="Organization name"
          name="name"
          value={name}
          onChange={setName}
          autoComplete="organization"
        />
        <AuthError message={error} />
        <button
          type="submit"
          disabled={isSubmitting}
          className="border border-fg px-3 py-2 text-xs text-fg hover:bg-fg hover:text-bg disabled:cursor-wait disabled:opacity-50"
        >
          {isSubmitting ? "Creating..." : "Create organization"}
        </button>
      </form>
    </AuthPage>
  );
}
