import createClient, { type Middleware } from "openapi-fetch";

import type { paths } from "./types";

export type problemDetailsSchema = {
  type: string;
  title: string;
  status: number;
  detail?: string | null;
  instance?: string | null;
  max_size?: number;
  document_id?: string;
  extensions?: Readonly<Record<string, unknown>> | null;
  errors?: ReadonlyArray<{
    loc: ReadonlyArray<string | number>;
    msg: string;
    type: string;
  }> | null;
};

export type ProblemDetails = problemDetailsSchema;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly type: string,
    readonly title: string,
    readonly detail: string | undefined,
    readonly instance: string | undefined,
    readonly errors:
      | ReadonlyArray<{
          loc: ReadonlyArray<string | number>;
          msg: string;
          type: string;
        }>
      | undefined,
    readonly extensions?: Readonly<Record<string, unknown>>,
  ) {
    super(detail !== undefined && detail.trim() !== "" ? detail : title);
    this.name = "ApiError";
  }

  get max_size(): number | undefined {
    const value = this.extensions?.max_size;
    return typeof value === "number" ? value : undefined;
  }

  get document_id(): string | undefined {
    const value = this.extensions?.document_id;
    return typeof value === "string" ? value : undefined;
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

/** A 404 for a missing row, or a 422 whose only complaint is a malformed id in the URL path. */
export function isNotFoundError(error: unknown): boolean {
  if (!isApiError(error)) return false;
  if (error.status === 404) return error.type !== "feature_disabled";
  return (
    error.status === 422 &&
    error.errors !== undefined &&
    error.errors.length > 0 &&
    error.errors.every((field) => field.loc[0] === "path")
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isFieldError(value: unknown): value is {
  loc: ReadonlyArray<string | number>;
  msg: string;
  type: string;
} {
  if (!isRecord(value) || !Array.isArray(value.loc)) {
    return false;
  }
  return (
    value.loc.every(
      (part) => typeof part === "string" || typeof part === "number",
    ) &&
    typeof value.msg === "string" &&
    typeof value.type === "string"
  );
}

function isProblemDetails(value: unknown): value is ProblemDetails {
  if (!isRecord(value)) {
    return false;
  }
  return (
    typeof value.type === "string" &&
    typeof value.title === "string" &&
    typeof value.status === "number" &&
    (value.detail === undefined ||
      value.detail === null ||
      typeof value.detail === "string") &&
    (value.instance === undefined ||
      value.instance === null ||
      typeof value.instance === "string") &&
    (value.max_size === undefined || typeof value.max_size === "number") &&
    (value.document_id === undefined ||
      typeof value.document_id === "string") &&
    (value.extensions === undefined ||
      value.extensions === null ||
      isRecord(value.extensions)) &&
    (value.errors === undefined ||
      value.errors === null ||
      (Array.isArray(value.errors) && value.errors.every(isFieldError)))
  );
}

function networkError(error: unknown): ApiError {
  const detail = error instanceof Error ? error.message : String(error);
  return new ApiError(
    0,
    "network_error",
    "Network error",
    detail,
    undefined,
    undefined,
  );
}

const safeFetch: typeof fetch = async (input, init) => {
  try {
    return await globalThis.fetch(input, init);
  } catch (error) {
    throw networkError(error);
  }
};

export function createApiClient({
  baseUrl,
  getToken,
}: {
  baseUrl: string;
  getToken: () => Promise<string | null>;
}) {
  const client = createClient<paths>({ baseUrl, fetch: safeFetch });
  const middleware: Middleware = {
    onRequest: async ({ request }) => {
      const headers = new Headers(request.headers);
      const token = await getToken();
      if (token !== null) {
        headers.set("Authorization", `Bearer ${token}`);
      } else {
        headers.delete("Authorization");
      }
      headers.set("X-Request-Id", globalThis.crypto.randomUUID());
      return new Request(request, { headers });
    },
    onResponse: async ({ response }) => {
      if (response.ok) {
        return response;
      }

      const bodyText = await response.text();
      const contentType = response.headers
        .get("content-type")
        ?.split(";", 1)[0]
        ?.trim();
      if (contentType?.toLowerCase() === "application/problem+json") {
        try {
          const body: unknown = JSON.parse(bodyText);
          if (isProblemDetails(body)) {
            const extensions = {
              ...(body.extensions ?? {}),
              ...(body.max_size === undefined
                ? {}
                : { max_size: body.max_size }),
              ...(body.document_id === undefined
                ? {}
                : { document_id: body.document_id }),
            };
            throw new ApiError(
              response.status,
              body.type,
              body.title,
              body.detail ?? undefined,
              body.instance ?? undefined,
              body.errors ?? undefined,
              Object.keys(extensions).length === 0 ? undefined : extensions,
            );
          }
        } catch (error) {
          if (isApiError(error)) {
            throw error;
          }
        }
      }

      throw new ApiError(
        response.status,
        "about:blank",
        response.statusText,
        undefined,
        undefined,
        undefined,
      );
    },
  };
  client.use(middleware);
  return client;
}
