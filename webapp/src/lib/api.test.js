import assert from "node:assert/strict";
import test from "node:test";
import {
  api,
  directUpload,
  directUploadPart,
  parseResponsePayload,
  storeSession,
} from "./api.js";

test("accepts a 204 response with an empty JSON body", async () => {
  const response = new Response(null, {
    status: 204,
    headers: { "content-type": "application/json" },
  });

  assert.equal(await parseResponsePayload(response), null);
});

test("accepts an empty successful JSON response", async () => {
  const response = new Response("", {
    status: 200,
    headers: { "content-type": "application/json" },
  });

  assert.equal(await parseResponsePayload(response), null);
});

test("parses a non-empty JSON response", async () => {
  const response = new Response(JSON.stringify({ uploaded: true }), {
    status: 200,
    headers: { "content-type": "application/json" },
  });

  assert.deepEqual(await parseResponsePayload(response), { uploaded: true });
});

test("an invalid public link does not refresh or clear an administrator session", async (context) => {
  storeSession({ token: "administrator-token", user: { id: "admin" } });
  const calls = [];
  context.mock.method(globalThis, "fetch", async (path, options) => {
    calls.push({ path, options });
    return new Response(
      JSON.stringify({ error: { message: "Gallery link expired" } }),
      {
        status: 401,
        headers: { "content-type": "application/json" },
      },
    );
  });
  await assert.rejects(
    api("/v2/public/gallery/expired"),
    /Gallery link expired/,
  );
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, "/api/v2/public/gallery/expired");
  assert.equal(calls[0].options.headers.has("Authorization"), false);
});

test("local image uploads preserve their binary content type", async (context) => {
  const photo = new Blob(["photo bytes"], { type: "image/jpeg" });
  context.mock.method(globalThis, "fetch", async (path, options) => {
    assert.equal(path, "/api/v2/public/uploads/photo");
    assert.equal(options.body, photo);
    assert.equal(options.headers.has("Content-Type"), false);
    assert.equal(options.headers.has("Authorization"), false);
    return new Response(null, { status: 204 });
  });

  await directUpload("/api/v2/public/uploads/photo", photo);
});

test("signed uploads omit application credentials and preserve signed URLs", async (context) => {
  const url = "https://storage.example/photo?X-Amz-Signature=signed";
  const file = new Blob(["photo"], { type: "image/jpeg" });
  context.mock.method(globalThis, "fetch", async (path, options) => {
    assert.equal(path, url);
    assert.equal(options.credentials, "omit");
    assert.equal(new Headers(options.headers).has("Authorization"), false);
    return new Response(null, { status: 200, headers: { etag: '"part-1"' } });
  });

  await directUpload(url, file);
  assert.equal(await directUploadPart(url, file), '"part-1"');
});

test("multipart uploads fail when the object store hides the ETag", async (context) => {
  context.mock.method(globalThis, "fetch", async () => new Response(null));
  await assert.rejects(
    directUploadPart("https://storage.example/part", new Blob(["part"])),
    /ETag/,
  );
});

test("simultaneous expired requests share one session refresh", async (context) => {
  const client = await import(
    `./api.js?test=${encodeURIComponent(context.name)}`
  );
  const events = new EventTarget();
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, "window");
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: events,
  });
  context.after(() => {
    if (previousWindow)
      Object.defineProperty(globalThis, "window", previousWindow);
    else delete globalThis.window;
  });
  client.storeSession({ token: "expired", user: { id: "admin" } });
  let refreshCalls = 0;
  let refreshedEvents = 0;
  events.addEventListener("fdx:session-refreshed", () => refreshedEvents++);
  context.mock.method(globalThis, "fetch", async (path, options) => {
    if (path === "/api/v2/auth/refresh") {
      refreshCalls++;
      return Response.json({
        data: { access_token: "fresh", user: { id: "admin" } },
      });
    }
    if (options.headers.get("Authorization") === "Bearer expired") {
      return Response.json({ detail: "Token expired" }, { status: 401 });
    }
    assert.equal(options.headers.get("Authorization"), "Bearer fresh");
    return Response.json({ ok: true });
  });

  assert.deepEqual(
    await Promise.all([client.api("/first"), client.api("/second")]),
    [{ ok: true }, { ok: true }],
  );
  assert.equal(refreshCalls, 1);
  assert.equal(refreshedEvents, 1);
});

test("network failures are actionable and do not expose fetch internals", async (context) => {
  context.mock.method(globalThis, "fetch", async () => {
    throw new TypeError("Failed to fetch");
  });
  await assert.rejects(
    api("/v2/public/gallery/test"),
    /Check your connection and try again/,
  );
});

test("server errors and malformed payloads never expose stack traces or HTML", async (context) => {
  context.mock.method(globalThis, "fetch", async () =>
    Response.json(
      { error: { message: "Traceback: SELECT secret FROM users" } },
      { status: 500 },
    ),
  );
  await assert.rejects(
    api("/v2/public/gallery/test"),
    /temporarily unavailable/,
  );
  context.mock.method(
    globalThis,
    "fetch",
    async () =>
      new Response("<html>proxy error</html>", {
        status: 502,
        headers: { "content-type": "application/json" },
      }),
  );
  await assert.rejects(
    api("/v2/public/gallery/test"),
    /temporarily unavailable/,
  );
});

test("public password recovery does not refresh or attach an existing session", async (context) => {
  storeSession({ token: "private-admin-token", user: { id: "admin" } });
  let calls = 0;
  context.mock.method(globalThis, "fetch", async (path, options) => {
    calls++;
    assert.equal(options.headers.has("Authorization"), false);
    return Response.json({ detail: "Invalid invitation" }, { status: 401 });
  });
  await assert.rejects(
    api("/v2/auth/invitations/expired/accept", {
      method: "POST",
      body: JSON.stringify({ password: "example-password" }),
    }),
    /Invalid invitation/,
  );
  assert.equal(calls, 1);
});

test("a stalled request times out with a retry message", async (context) => {
  const { fetchWithTimeout } = await import("./api.js");
  context.mock.method(
    globalThis,
    "fetch",
    async (_, options) =>
      new Promise((_, reject) =>
        options.signal.addEventListener("abort", () =>
          reject(new DOMException("Aborted", "AbortError")),
        ),
      ),
  );
  await assert.rejects(
    fetchWithTimeout("/example", { timeoutMs: 5 }),
    /took too long/,
  );
});
