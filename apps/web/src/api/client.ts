import createClient, { type Middleware } from "openapi-fetch";

import type { paths } from "./types";

export type problemDetailsSchema = {
  type: string;
  title: string;
  status: number;
  detail?: string | null;
  instance?: string | null;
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
  ) {
    super(`${status.toString()} ${title}`);
    this.name = "ApiError";
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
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
            throw new ApiError(
              response.status,
              body.type,
              body.title,
              body.detail ?? undefined,
              body.instance ?? undefined,
              body.errors ?? undefined,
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
