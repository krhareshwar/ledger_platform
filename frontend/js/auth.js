// Session handling. Tokens live in sessionStorage: cleared when the tab closes.
import { send, ApiError } from "./api.js";

const STORE = "ledger.session";
let user = null;
let refreshing = null;
let onExpired = () => {};

export const currentUser = () => user;
export const hasSession = () => load() !== null;
export const setExpiredHandler = (handler) => (onExpired = handler);

function load() {
  try {
    return JSON.parse(sessionStorage.getItem(STORE));
  } catch {
    return null;
  }
}
function save(tokens) {
  sessionStorage.setItem(STORE, JSON.stringify({
    access: tokens.access_token, refresh: tokens.refresh_token,
  }));
}
function clear() {
  sessionStorage.removeItem(STORE);
  user = null;
}
function expire() {
  clear();
  onExpired();
  return new ApiError(401, "SESSION_EXPIRED", "Your session has expired. Log in again.");
}

// Refresh tokens work only once, so all callers share a single refresh request.
export function refreshSession() {
  refreshing ??= doRefresh().finally(() => (refreshing = null));
  return refreshing;
}
async function doRefresh() {
  const session = load();
  if (!session) throw expire();
  try {
    const { data } = await send("POST", "/api/v1/auth/refresh",
      { body: { refresh_token: session.refresh } });
    // If the user logged out meanwhile, do not bring the session back.
    if (load()?.refresh === session.refresh) save(data);
  } catch (error) {
    // 429, 503 or a network problem keep the session so the user can retry.
    if (error.status === 401 || error.status === 422) throw expire();
    throw error;
  }
}

// An authenticated request: on 401, refresh once and repeat the same request.
export async function authed(method, path, options = {}) {
  const used = load()?.access;
  if (!used) throw expire();
  try {
    return await send(method, path, { ...options, token: used });
  } catch (error) {
    if (error.status !== 401) throw error;
  }
  if (load()?.access === used) await refreshSession();
  try {
    return await send(method, path, { ...options, token: load()?.access });
  } catch (error) {
    if (error.status === 401) throw expire();
    throw error;
  }
}

export async function loadUser() {
  user = (await authed("GET", "/api/v1/auth/me")).data;
  return user;
}
export async function login(email, password) {
  const { data } = await send("POST", "/api/v1/auth/login",
    { body: { email, password } });
  save(data);
  return loadUser();
}
export async function register(email, password) {
  await send("POST", "/api/v1/auth/register", { body: { email, password } });
  return login(email, password);
}
// Returns false if the server could not be told to revoke the session.
export async function logout() {
  const session = load();
  clear();
  if (!session) return true;
  try {
    await send("POST", "/api/v1/auth/logout",
      { body: { refresh_token: session.refresh } });
    return true;
  } catch {
    return false;
  }
}
