import type { components } from "./schema";
import { reportConnection } from "./connection";

export type Schemas = components["schemas"];

export class ApiError extends Error {
  constructor(
    public readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** A thin layer on `fetch`; the types come from the generated `schema.d.ts`. */
async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
    });
  } catch {
    reportConnection(false);
    throw new ApiError("NETWORK", "Mất kết nối với app");
  }
  reportConnection(true);
  if (response.status === 204) return undefined as T;
  let data: unknown = null;
  try {
    data = await response.json();
  } catch {
    // not JSON: fall through to the generic error
  }
  if (!response.ok) {
    // Error bodies are always {code, message}; the API description does not list them.
    const error = data as { code?: string; message?: string } | null;
    throw new ApiError(error?.code ?? "HTTP_ERROR", error?.message ?? "Yêu cầu không thực hiện được");
  }
  return data as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  del: <T>(path: string) => request<T>("DELETE", path),
};
