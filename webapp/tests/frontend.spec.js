import { test, expect } from "@playwright/test";

const organization = {
  id: "org-1",
  name: "Review organization",
  type: "COLLEGE",
  status: "active",
  contactName: "Review owner",
  contactEmail: "owner@example.test",
  phone: "",
  retentionDays: 90,
  expiry: "2027-09-11",
  storageLimitGB: 100,
  storageUsedGB: 1,
  users: 2,
  events: 1,
};
const event = {
  id: "event-1",
  name: "Review event",
  organization: "Review organization",
  status: "active",
  date: "2026-09-11",
  expiresAt: "2026-12-10",
  photos: 0,
  participants: 45,
  matched: 0,
  delivered: 0,
  location: "Review studio",
  retentionDays: 90,
  deliveryReadiness: {
    state: "no_photos",
    photosTotal: 0,
    photosReady: 0,
    ready: false,
  },
  participantsList: [],
  photosList: [],
  matchCounts: { high: 0 },
  deliveryCounts: { ready: 0 },
  facesDetected: 0,
  enrolled: 0,
};
const participants = Array.from({ length: 45 }, (_, i) => ({
  id: `p-${i}`,
  name: `Participant ${String(i + 1).padStart(2, "0")}`,
  email: `participant-${i}@example.test`,
  event: "Review event",
  eventId: "event-1",
  enrollment: "invited",
  matches: i,
  delivery: "pending",
  uploadedAt: "2026-09-11T10:00:00Z",
}));
const user = (role) => ({
  id: "user-1",
  role,
  name: "Review user",
  email: "review@example.test",
  organizationId: organization.id,
  organizationName: organization.name,
  status: "active",
});
async function mockApi(page, role = "org_admin", mode = "filled") {
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace("/api", "");
    if (path === "/v2/auth/refresh")
      return route.fulfill({
        status: role ? 200 : 401,
        json: role
          ? { data: { access_token: "test-session", user: user(role) } }
          : { error: { message: "Sign in required" } },
      });
    let body = { items: [], total: 0 };
    if (path.startsWith("/v2/") && path.endsWith("/logs"))
      return route.fulfill({ json: { data: [], meta: { total: 0 } } });
    if (path.endsWith("/organizations"))
      body = { items: mode === "empty" ? [] : [organization] };
    else if (path.endsWith("/dashboard"))
      body = {
        organization,
        organizations: [],
        services: [],
        events: [],
        logs: [],
        stats: {
          organizations: 0,
          activeOrganizations: 0,
          organizationUsers: 0,
          events: 0,
          expiringData: 0,
          photos: 0,
          participants: 0,
          enrolled: 0,
          matched: 0,
          delivered: 0,
        },
      };
    else if (path.endsWith("/system"))
      body = { services: [], queues: {}, recentEmails: [], emails: {} };
    else if (path.endsWith("/settings")) body = organization;
    else if (path.endsWith("/events/event-1")) body = event;
    else if (path.endsWith("/events"))
      body = { items: mode === "empty" ? [] : [event] };
    else if (path.endsWith("/participants"))
      body = { items: mode === "empty" ? [] : participants };
    else if (path.endsWith("/team") || path === "/admin/users")
      body = {
        items:
          mode === "empty"
            ? []
            : [{ ...user("staff"), invite: "accepted", lastActive: null }],
      };
    else if (path.includes("/public/gallery/"))
      body = {
        data: {
          event_name: "Review event",
          organization_name: organization.name,
          photos: [],
          expires_at: "2027-01-01T00:00:00Z",
        },
      };
    else if (path.includes("/public/enrollment/"))
      body = {
        data: {
          event_name: "Review event",
          organization_name: organization.name,
          participant_name: "Review participant",
          expires_at: "2027-01-01T00:00:00Z",
          consent_text: "I consent to face matching.",
          max_upload_bytes: 15728640,
        },
      };
    return route.fulfill({ json: body });
  });
}

const routeGroups = {
  org_admin: [
    "/organization",
    "/organization/events",
    "/organization/events/event-1",
    "/organization/participants",
    "/organization/uploads",
    "/organization/processing",
    "/organization/deliveries",
    "/organization/team",
    "/organization/settings",
    "/organization/logs",
  ],
  super_admin: [
    "/admin",
    "/admin/organizations",
    "/admin/users",
    "/admin/system",
    "/admin/logs",
  ],
  collaborator: ["/collaborator", "/collaborator/events"],
};
for (const width of [375, 768, 1024, 1440]) {
  test(`workspace routes fit ${width}px with a single primary heading`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    const errors = [];
    page.on("pageerror", (e) => {
      errors.push(e.message);
      console.log("PAGE ERROR", page.url(), e.message);
    });
    for (const [role, paths] of Object.entries(routeGroups)) {
      await page.unroute("**/api/**");
      await mockApi(page, role);
      for (const path of paths) {
        console.log("Checking", width, path);
        await page.goto(path);
        await expect(page.locator("main .page-head h1"), path).toBeVisible();
        await expect(page.locator("h1")).toHaveCount(1);
        await expect(page.locator(".state-skeleton")).toHaveCount(0);
        expect(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          path,
        ).toBe(true);
        expect(
          await page
            .locator("main")
            .evaluate((el) => el.scrollWidth <= el.clientWidth),
          path,
        ).toBe(true);
        const tiny = await page
          .locator("main")
          .evaluate((el) =>
            [...el.querySelectorAll("p,span,label,button,td,th")]
              .filter(
                (e) =>
                  e.getClientRects().length &&
                  parseFloat(getComputedStyle(e).fontSize) < 12,
              )
              .map((e) => e.outerHTML.slice(0, 150)),
          );
        expect(tiny, path).toEqual([]);
      }
    }
    expect(errors).toEqual([]);
  });
  test(`public authentication fits ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await mockApi(page, null);
    for (const path of [
      "/login",
      "/forgot-password",
      "/reset-password/test-token",
      "/accept-invite/test-token",
      "/gallery/test-token",
      "/enroll/test-token",
    ]) {
      await page.goto(path);
      await expect(page.locator("h1")).toHaveCount(1);
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
        path,
      ).toBe(true);
    }
  });
}

test("pagination preserves search, sort and page size across refresh and Back", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto("/organization/participants");
  const region = page.getByRole("region", {
    name: "Participant records",
    exact: true,
  });
  await expect(region.locator("tbody tr")).toHaveCount(20);
  await region.getByRole("button", { name: "Next", exact: true }).click();
  await expect(region.locator("tbody tr").first()).toContainText(
    "Participant 21",
  );
  await page.reload();
  await expect(region.locator("tbody tr").first()).toContainText(
    "Participant 21",
  );
  await page
    .getByLabel("Search name or email", { exact: true })
    .fill("Participant 0");
  await expect(region.locator("tbody tr")).toHaveCount(9);
  await expect(region.getByRole("button", { name: "Previous" })).toBeDisabled();
  await expect(page).toHaveURL(/search=Participant\+0/);
  await region.getByLabel("Sort by").selectOption("name:desc");
  await expect(region.locator("tbody tr").first()).toContainText(
    "Participant 09",
  );
  await page.reload();
  await expect(
    page.getByLabel("Search name or email", { exact: true }),
  ).toHaveValue("Participant 0");
  await page
    .getByRole("button", { name: "Clear search name or email" })
    .click();
  await region.getByLabel("Rows per page").selectOption("10");
  await expect(region.locator("tbody tr")).toHaveCount(10);
  await region.getByRole("button", { name: "Next", exact: true }).click();
  await page.goBack();
  await expect(region.getByRole("button", { name: "Previous" })).toBeDisabled();
  await page
    .getByLabel("Search name or email", { exact: true })
    .fill("missing-person");
  await expect(page.getByText("No participants found.")).toBeVisible();
});

test("password recovery prevents duplicate submissions and preserves input on network failure", async ({
  page,
}) => {
  await mockApi(page, null);
  let requests = 0;
  await page.route("**/api/v2/auth/forgot-password", async (route) => {
    requests++;
    await new Promise((resolve) => setTimeout(resolve, 500));
    await route.abort("failed");
  });
  await page.goto("/forgot-password");
  await page.getByLabel("Email", { exact: true }).fill("review@example.test");
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByRole("button", { name: "Sending…" })).toBeDisabled();
  await page.locator("form").evaluate((form) => {
    form.requestSubmit();
    form.requestSubmit();
  });
  await expect(page.getByRole("alert")).toContainText("Check your connection");
  expect(requests).toBe(1);
  await expect(page.getByLabel("Email", { exact: true })).toHaveValue(
    "review@example.test",
  );
  await page.unroute("**/api/v2/auth/forgot-password");
  await page.route("**/api/v2/auth/forgot-password", (route) =>
    route.fulfill({ json: { data: { message: "sent" } } }),
  );
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByRole("status")).toContainText("If an account");
});

test("password visibility and mismatch validation work without losing entered values", async ({
  page,
}) => {
  await mockApi(page, null);
  await page.goto("/reset-password/test-token");
  await page
    .getByLabel("New password", { exact: true })
    .fill("example-password");
  await page
    .getByRole("button", { name: "Show password", exact: true })
    .first()
    .click();
  await expect(
    page.getByLabel("New password", { exact: true }),
  ).toHaveAttribute("type", "text");
  await page
    .getByLabel("Confirm password", { exact: true })
    .fill("different-password");
  await page
    .getByRole("button", { name: "Reset password", exact: true })
    .click();
  await expect(page.getByRole("alert")).toContainText("Passwords do not match");
  await expect(page.getByLabel("New password", { exact: true })).toHaveValue(
    "example-password",
  );
});

test("modal and mobile navigation trap focus, support Escape and restore focus", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto("/organization/events");
  const trigger = page
    .getByRole("button", { name: "Create event", exact: true })
    .first();
  await trigger.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  for (let i = 0; i < 16; i++) {
    await page.keyboard.press("Tab");
    expect(
      await dialog.evaluate((el) => el.contains(document.activeElement)),
    ).toBe(true);
  }
  await page.getByLabel("Event name", { exact: true }).fill("Unsaved event");
  await page.keyboard.press("Escape");
  await expect(trigger).toBeFocused();
  await trigger.click();
  await expect(page.getByLabel("Event name", { exact: true })).toHaveValue(
    "Unsaved event",
  );
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 375, height: 800 });
  const menu = page.getByRole("button", { name: "Open navigation" });
  await menu.click();
  const nav = page.getByRole("dialog", { name: "Workspace navigation" });
  await expect(nav).toBeVisible();
  for (let i = 0; i < 14; i++) {
    await page.keyboard.press("Tab");
    expect(
      await nav.evaluate((el) => el.contains(document.activeElement)),
    ).toBe(true);
  }
  await page.keyboard.press("Escape");
  await expect(menu).toBeFocused();
});

test("workspace loading, retry, empty collections and staff restrictions", async ({
  page,
}) => {
  await mockApi(page, "staff", "empty");
  let fail = true;
  await page.route("**/api/organization/team", (route) =>
    route.fulfill({ status: 403, json: { detail: "Forbidden" } }),
  );
  await page.route("**/api/organization/events", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 300));
    await route.fulfill(
      fail
        ? { status: 503, body: "<html>Internal failure</html>" }
        : { json: { items: [] } },
    );
  });
  await page.goto("/organization/events");
  await expect(page.getByRole("status")).toContainText("Loading");
  await expect(page.getByRole("alert")).toContainText(
    "temporarily unavailable",
  );
  fail = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("No events yet")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Create event", exact: true }),
  ).toHaveCount(0);
  await page.goto("/organization/settings");
  await expect(page).toHaveURL("/organization");
});

test("audit pagination reaches records beyond the former 200-record cap", async ({
  page,
}) => {
  await mockApi(page, "super_admin");
  const requests = [];
  await page.route("**/api/v2/admin/logs?*", (route) => {
    const params = new URL(route.request().url()).searchParams;
    const page = Number(params.get("page"));
    const size = Number(params.get("page_size"));
    requests.push({ page, size });
    const data = Array.from(
      { length: Math.max(0, Math.min(size, 241 - (page - 1) * size)) },
      (_, i) => ({
        id: `log-${(page - 1) * size + i}`,
        created_at: "2026-09-11T00:00:00Z",
        actor: "Review owner",
        action: `Action ${(page - 1) * size + i + 1}`,
        details: "Record details",
        level: "info",
      }),
    );
    return route.fulfill({ json: { data, meta: { total: 241 } } });
  });
  await page.goto("/admin/logs?audit-logs-records-page=11");
  const region = page.getByRole("region", {
    name: "Audit logs records",
    exact: true,
  });
  await expect(region.locator("tbody tr").first()).toContainText("Action 201");
  await expect(region.getByRole("status")).toContainText("201–220 of 241");
  await region.getByRole("button", { name: "Next", exact: true }).click();
  await expect(region.locator("tbody tr").first()).toContainText("Action 221");
  expect(
    requests.some((request) => request.page === 12 && request.size === 20),
  ).toBe(true);
  await page.goto("/admin/logs?audit-logs-records-page=999");
  await expect(page).toHaveURL(/audit-logs-records-page=13/);
  await expect(region.locator("tbody tr")).toHaveCount(1);
});

test("account suspension requires explicit confirmation", async ({ page }) => {
  await mockApi(page, "super_admin");
  let updates = 0;
  await page.route("**/api/admin/organizations/org-1", (route) => {
    updates++;
    return route.fulfill({ json: { ...organization, status: "suspended" } });
  });
  await page.goto("/admin/organizations");
  await page.getByRole("checkbox", { name: "Account active" }).click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toBeVisible();
  expect(updates).toBe(0);
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
  expect(updates).toBe(0);
  await page.getByRole("checkbox", { name: "Account active" }).click();
  await dialog
    .getByRole("button", { name: "Suspend organization", exact: true })
    .click();
  await expect(dialog).toBeHidden();
  expect(updates).toBe(1);
});

test("participant import validates file selection and keeps input after a failed request", async ({
  page,
}) => {
  await mockApi(page);
  await page.goto("/organization/participants");
  await page
    .getByRole("button", { name: "Import participants", exact: true })
    .click();
  const dialog = page.getByRole("dialog");
  await dialog.locator("input[type=file]").setInputFiles({
    name: "wrong.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("not a participant list"),
  });
  await expect(dialog.getByRole("alert")).toContainText("allowed formats");
  await dialog.locator("input[type=file]").setInputFiles({
    name: "participants.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("Name,Email\nReview,review@example.test"),
  });
  await expect(
    dialog.getByRole("button", { name: "Remove participants.csv" }),
  ).toBeVisible();
  await page.route("**/api/v2/events/event-1/participant-imports", (route) =>
    route.abort("failed"),
  );
  await dialog.getByRole("button", { name: "Validate import" }).click();
  await expect(dialog.getByRole("alert")).toContainText("connection");
  await expect(
    dialog.getByRole("button", { name: "Remove participants.csv" }),
  ).toBeVisible();
  await dialog.getByRole("button", { name: "Remove participants.csv" }).click();
  await expect(
    dialog.getByRole("button", { name: "Validate import" }),
  ).toBeDisabled();
});

test("long organization names and contacts wrap at all required widths", async ({
  page,
}) => {
  await mockApi(page, "super_admin");
  await page.route("**/api/admin/organizations", (route) =>
    route.fulfill({
      json: {
        items: [
          {
            ...organization,
            name: "Organization" + "W".repeat(150),
            contactName: "Contact" + "W".repeat(100),
            contactEmail: "long-contact" + "w".repeat(100) + "@example.test",
          },
        ],
      },
    }),
  );
  for (const width of [375, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/admin/organizations");
    await expect(page.locator(".organization-detail")).toBeVisible();
    expect(
      await page
        .locator("main")
        .evaluate((el) => el.scrollWidth <= el.clientWidth),
    ).toBe(true);
    await page.screenshot({
      path: test.info().outputPath(`organizations-${width}.png`),
      fullPage: true,
    });
  }
});
