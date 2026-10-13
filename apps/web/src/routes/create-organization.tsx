import { useEffect, useRef, useState } from "react";
import { createFileRoute, useNavigate } from "@tanstack/react-router";

import {
  authButtonClass,
  AuthError,
  AuthField,
  AuthPage,
} from "@/components/AuthPage";
import { SignOutButton } from "@/components/SignOutButton";
import {
  authClient,
  authError,
  type AuthFieldErrors,
  setFieldError,
  validateRequired,
} from "@/lib/auth";
import { switchOrganization } from "@/lib/bootCache";
import { queryClient } from "@/lib/query";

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

// Creates the organization in the auth service and makes it active; /provision then sets it up.
export function CreateOrganization() {
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [fieldErrors, setFieldErrors] = useState<AuthFieldErrors>({});
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const nameRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    nameRef.current?.focus();
  }, []);

  function showFailure(failure: unknown, fallback: string): void {
    const err = authError(failure, fallback);
    if (err.field) {
      setFieldErrors({ [err.field]: err.message });
      nameRef.current?.focus();
    } else {
      setError(err.message);
    }
  }

  async function submit(): Promise<void> {
    const nameError = validateRequired(name, "Enter an organization name.");
    if (nameError) {
      setFieldErrors({ name: nameError });
      nameRef.current?.focus();
      return;
    }

    setFieldErrors({});
    setError(null);
    setIsSubmitting(true);
    try {
      const response = await authClient.organization.create({
        name,
        slug: slugFromName(name),
      });
      if (response.error) {
        showFailure(response.error, "Unable to create organization.");
        return;
      }
      // Make the new organization the active one explicitly: the session cookie cache can still carry
      // the old (empty) active organization, and /provision provisions whatever is active. The switch
      // also drops the previous organization's cache, which this tab may still hold.
      const activeError = await switchOrganization(queryClient, response.data.id);
      if (activeError) {
        showFailure(activeError, "Unable to open the new organization.");
        return;
      }
      const session = await authClient.getSession();
      if (session.data) authClient.hydrateSession(session.data);
      await navigate({ to: "/provision" });
    } catch (submitError) {
      showFailure(submitError, "Unable to create organization.");
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthPage title="Create organization" footer={<SignOutButton />}>
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <AuthField
          label="Organization name"
          name="name"
          value={name}
          onChange={(val) => {
            setName(val);
            if (fieldErrors.name) {
              setFieldErrors((prev) =>
                setFieldError(prev, "name", validateRequired(val, "Enter an organization name.")),
              );
            }
          }}
          autoComplete="organization"
          autoFocus
          inputRef={nameRef}
          error={fieldErrors.name}
          locked={isSubmitting}
        />
        <AuthError message={error} />
        <button type="submit" disabled={isSubmitting} className={authButtonClass()}>
          {isSubmitting ? "Creating organization..." : "Create organization"}
        </button>
      </form>
    </AuthPage>
  );
}
