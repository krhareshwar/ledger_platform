// One place for HTTP. No tokens are stored or logged here.
import { API_BASE_URL, REQUEST_TIMEOUT_MS } from "./config.js";

export class ApiError extends Error {
  constructor(status, code, message, details = [], requestId = null) {
    super(message);
    Object.assign(this, { status, code, details, requestId });
  }
}

export async function send(method, path, { body, token, headers = {} } = {}) {
  const allHeaders = { Accept: "application/json", ...headers };
  if (body !== undefined) allHeaders["Content-Type"] = "application/json";
  if (token) allHeaders.Authorization = `Bearer ${token}`;

  let response;
  let text;
  try {
    response = await fetch(API_BASE_URL + path, {
      method,
      headers: allHeaders,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
    text = await response.text();
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "No response from the server.");
  }

  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    if (response.ok) {
      throw new ApiError(0, "BAD_RESPONSE", "The server sent an unreadable reply.");
    }
  }
  if (!response.ok) {
    const error = data?.error ?? {};
    throw new ApiError(
      response.status,
      error.code ?? "HTTP_ERROR",
      error.message ?? `Request failed (${response.status}).`,
      error.details ?? [],
      error.request_id ?? null,
    );
  }
  return { data, replayed: response.headers.get("Idempotent-Replayed") === "true" };
}
