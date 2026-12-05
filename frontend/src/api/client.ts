import { ApiError } from "@/api/errors";
import { mockRequest } from "@/api/mock";

export { ApiError };

/** `live` (default) calls the API through the Vite proxy; `mock` serves saved responses in src/mocks. */
export const API_MODE: "mock" | "live" =
  import.meta.env.VITE_API_MODE === "mock" ? "mock" : "live";

async function request<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
  if (API_MODE === "mock") return mockRequest<T>(method, path, body);

  const res = await fetch(path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = (await res.json()) as { detail?: unknown };
      if (data.detail !== undefined) {
        detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
    } catch {
      // body was not JSON; keep the status text
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body: unknown) => request<T>("POST", path, body),
};
