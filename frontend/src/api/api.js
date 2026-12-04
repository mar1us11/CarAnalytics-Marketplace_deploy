const API_URL = import.meta.env.VITE_API_URL ?? "/api";

function getErrorMessage(data, fallback) {
  const detail = data?.detail;

  if (typeof detail === "string") {
    return detail;
  }

  if (Array.isArray(detail)) {
    const first = detail[0];

    if (typeof first === "string") {
      return first;
    }

    if (first?.msg) {
      return first.msg;
    }
  }

  return fallback;
}

const sessionExpiredListeners = new Set();

export function onSessionExpired(listener) {
  sessionExpiredListeners.add(listener);
  return () => sessionExpiredListeners.delete(listener);
}

function notifySessionExpired() {
  sessionExpiredListeners.forEach((listener) => {
    try {
      listener();
    } catch {
      // ignore subscriber errors
    }
  });
}

let refreshPromise = null;

async function attemptRefresh() {
  if (!refreshPromise) {
    refreshPromise = fetch(`${API_URL}/users/refresh`, {
      method: "POST",
      headers: { "X-Requested-With": "XMLHttpRequest" },
      credentials: "include",
    })
      .then((res) => {
        if (!res.ok) {
          throw new Error("Refresh failed");
        }
        return res.json().catch(() => null);
      })
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
}

const AUTH_NO_REFRESH_PREFIXES = [
  "/users/login",
  "/users/register",
  "/users/refresh",
  "/users/logout",
  "/users/forgot-password",
  "/users/reset-password",
];

export async function apiRequest(
  endpoint,
  {
    method = "GET",
    body,
    headers = {},
    signal,
    skipRefresh = false,
  } = {}
) {
  const requestHeaders = {
    "X-Requested-With": "XMLHttpRequest",
    ...headers,
  };

  if (body !== undefined) {
    requestHeaders["Content-Type"] = "application/json";
  }

  let res = await fetch(`${API_URL}${endpoint}`, {
    method,
    headers: requestHeaders,
    credentials: "include",
    signal,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  const canRefresh =
    !skipRefresh &&
    !AUTH_NO_REFRESH_PREFIXES.some((prefix) => endpoint.startsWith(prefix));

  if (res.status === 401 && canRefresh) {
    try {
      await attemptRefresh();
      res = await fetch(`${API_URL}${endpoint}`, {
        method,
        headers: requestHeaders,
        credentials: "include",
        signal,
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
    } catch {
      notifySessionExpired();
    }
  }

  const data = await res.json().catch(() => null);

  if (!res.ok) {
    const error = new Error(
      getErrorMessage(data, `Request failed (${res.status})`)
    );
    error.status = res.status;
    error.detail = data?.detail;
    throw error;
  }

  return data;
}

export { API_URL };
