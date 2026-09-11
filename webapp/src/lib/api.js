let accessToken = null;
let refreshPromise = null;

export async function fetchWithTimeout(path, options = {}) {
  const { timeoutMs = 30000, ...init } = options;
  const controller = new AbortController();
  const abort = () => controller.abort();
  if (init.signal?.aborted) abort();
  init.signal?.addEventListener("abort", abort, { once: true });
  const timer = setTimeout(abort, timeoutMs);
  try {
    return await fetch(path, { ...init, signal: controller.signal });
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new Error(
      controller.signal.aborted
        ? "The request took too long. Please try again."
        : "Unable to connect. Check your connection and try again.",
    );
  } finally {
    clearTimeout(timer);
    init.signal?.removeEventListener("abort", abort);
  }
}

export function responseError(status, payload) {
  const messages = {
    401: "Your session or link has expired. Sign in again or request a new link.",
    403: "You do not have permission to perform this action. Contact your administrator.",
    404: "This item is no longer available. Refresh the page or check the link.",
    409: "This item changed or already exists. Refresh and try again.",
    429: "Too many requests. Please wait a moment before trying again.",
  };
  if (status >= 500)
    return "The service is temporarily unavailable. Please try again shortly.";
  if (status === 429) return messages[429];
  const detail = payload?.error?.message ?? payload?.detail ?? payload?.message;
  if (
    typeof detail === "string" &&
    detail.length < 500 &&
    !/[<>]|Traceback|SQL|Exception/i.test(detail)
  )
    return detail;
  return messages[status] ?? "Check the entered details and try again.";
}

function normalizeUser(user) {
  if (!user) return null;
  return {
    ...user,
    organizationId: user.organizationId ?? user.organization_id ?? null,
    organizationName: user.organizationName ?? user.organization_name ?? null,
  };
}

function normalizeV2Session(payload) {
  const data = payload?.data ?? payload;
  return {
    token: data?.access_token ?? data?.token ?? null,
    expiresIn: data?.expires_in,
    user: normalizeUser(data?.user),
  };
}

export function storeSession(rawSession) {
  const session = normalizeV2Session(rawSession);
  accessToken = session.token;
  return session;
}

export function clearSession() {
  accessToken = null;
  window.dispatchEvent(new Event("fdx:session-cleared"));
}

async function refreshSession() {
  if (!refreshPromise) {
    refreshPromise = fetchWithTimeout("/api/v2/auth/refresh", {
      method: "POST",
      credentials: "include",
    })
      .then(async (response) => {
        if (!response.ok)
          throw new Error("Your session expired. Please sign in again.");
        const session = storeSession(await response.json());
        window.dispatchEvent(
          new CustomEvent("fdx:session-refreshed", { detail: session }),
        );
        return session;
      })
      .catch((error) => {
        clearSession();
        throw error;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
}

export async function initializeSession() {
  try {
    return await refreshSession();
  } catch {
    return null;
  }
}

async function request(path, options = {}, retry = true) {
  const headers = new Headers(options.headers || {});
  const isPublic =
    path.includes("/public/") ||
    (path.includes("/auth/") && !path.endsWith("/logout"));
  if (accessToken && !isPublic)
    headers.set("Authorization", `Bearer ${accessToken}`);
  if (typeof options.body === "string" && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetchWithTimeout(path, {
    ...options,
    headers,
    credentials: "include",
  });
  if (
    response.status === 401 &&
    retry &&
    !isPublic &&
    !path.endsWith("/auth/refresh")
  ) {
    await refreshSession();
    return request(path, options, false);
  }
  const payload = await parseResponsePayload(response).catch((error) => {
    if (response.ok) throw error;
    return null;
  });
  if (!response.ok) {
    throw new Error(responseError(response.status, payload));
  }
  return payload;
}

export async function parseResponsePayload(response) {
  const contentType = response.headers.get("content-type") || "";
  if (!contentType.includes("application/json")) return null;

  const text = await response.text();
  if (!text.trim()) return null;

  try {
    return JSON.parse(text);
  } catch {
    throw new Error(
      "The service returned an unexpected response. Please try again.",
    );
  }
}

export function api(path, options = {}) {
  return request(`/api${path}`, options);
}

export async function directUpload(url, file, headers = {}) {
  if (url.startsWith("/")) {
    return request(
      url,
      { method: "PUT", headers, body: file, timeoutMs: 600000 },
      false,
    );
  }

  // Presigned URLs authenticate through their signature alone.
  const response = await fetchWithTimeout(url, {
    method: "PUT",
    headers,
    body: file,
    credentials: "omit",
    timeoutMs: 600000,
  });
  if (!response.ok) throw new Error(responseError(response.status, null));
  return null;
}

export async function directUploadPart(url, bytes) {
  const response = await fetchWithTimeout(url, {
    method: "PUT",
    body: bytes,
    credentials: "omit",
    timeoutMs: 600000,
  });
  if (!response.ok) throw new Error(responseError(response.status, null));
  const etag = response.headers.get("etag");
  if (!etag)
    throw new Error("Object storage did not expose the multipart ETag header");
  return etag;
}

export async function loginRequest(email, password) {
  const payload = await request(
    "/api/v2/auth/login",
    {
      method: "POST",
      body: JSON.stringify({ email, password }),
    },
    false,
  );
  return storeSession(payload);
}

export async function logoutRequest() {
  try {
    await request("/api/v2/auth/logout", { method: "POST" }, false);
  } catch {
    // Local session state must still be cleared if the network is unavailable.
  } finally {
    clearSession();
  }
}
