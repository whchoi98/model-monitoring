import { expect, test, type Page } from "@playwright/test";
import { mockApi } from "./fixtures";

const seed = () => [
  { id: 1, username: "admin", approved: 1, created_at: "2026-05-01T00:00:00Z" },
  { id: 2, username: "member@example.com", approved: 1, created_at: "2026-10-02T03:00:00Z" },
  { id: 3, username: "first-request@example.com", approved: 0, created_at: "2026-12-20T03:00:00Z" },
  { id: 4, username: "second-request@example.com", approved: 0, created_at: "2026-12-25T03:00:00Z" },
];

/** A stateful admin API: approvals and deletions show up in the next list. */
async function signIn(page: Page, username: string, lang: "ko" | "en" = "ko") {
  await mockApi(page);
  await page.addInitScript((language) => {
    localStorage.setItem("lang", language);
    localStorage.setItem("auth_token", "admin-fixture-token");
  }, lang);
  await page.route("**/api/auth/me", (route) => route.fulfill({ json: { id: 1, username } }));
  const state = { users: seed(), calls: [] as string[], failNext: false };
  await page.route("**/api/admin/**", async (route) => {
    const request = route.request();
    const path = decodeURIComponent(new URL(request.url()).pathname);
    state.calls.push(`${request.method()} ${path}`);
    if (request.headers().authorization !== "Bearer admin-fixture-token") return route.fulfill({ status: 401, json: { detail: "no token" } });
    if (request.method() !== "GET" && state.failNext) {
      state.failNext = false;
      return route.fulfill({ status: 500, json: { detail: "boom" } });
    }
    const name = path.split("/")[4];
    if (request.method() === "POST") state.users = state.users.map((user) => user.username === name ? { ...user, approved: 1 } : user);
    if (request.method() === "DELETE") state.users = state.users.filter((user) => user.username !== name);
    return route.fulfill({ json: request.method() === "GET" ? { users: state.users } : { ok: true, message: "" } });
  });
  return state;
}

test("the administrator approves a request and it moves out of the waiting list", async ({ page }) => {
  const state = await signIn(page, "admin");
  await page.goto("/");
  await page.getByRole("navigation", { name: "주요 메뉴" }).getByRole("link", { name: "사용자 관리", exact: true }).click();
  await expect(page).toHaveURL(/\/admin$/);
  await expect(page).toHaveTitle("사용자 관리 | LLM Monitor");
  await expect(page.getByTestId("admin-user-counts")).toHaveText("승인 대기 2명, 전체 4명");
  const names = page.locator("tbody tr td:first-child");
  await expect(names).toHaveText(["first-request@example.com", "second-request@example.com", "admin", "member@example.com"]);

  await page.getByRole("button", { name: "first-request@example.com 승인" }).click();
  await expect(page.getByRole("status").filter({ hasText: "first-request@example.com 계정을 승인했습니다." })).toBeVisible();
  await expect(page.getByTestId("admin-user-counts")).toHaveText("승인 대기 1명, 전체 4명");
  await expect(names.first()).toHaveText("second-request@example.com");
  await expect(page.getByRole("button", { name: "first-request@example.com 승인" })).toHaveCount(0);
  expect(state.calls).toContain("POST /api/admin/users/first-request@example.com/approve");
});

test("deleting an account asks first, and a failure keeps the account", async ({ page }) => {
  const state = await signIn(page, "admin");
  await page.goto("/admin");
  await expect(page.getByRole("button", { name: "admin 삭제", exact: true })).toHaveCount(0);

  await page.getByRole("button", { name: "member@example.com 삭제" }).click();
  const dialog = page.getByRole("dialog", { name: "계정 삭제" });
  await expect(dialog).toContainText("member@example.com 계정을 삭제할까요?");
  await dialog.getByRole("button", { name: "취소" }).click();
  await expect(dialog).toHaveCount(0);
  expect(state.calls.filter((call) => call.startsWith("DELETE"))).toEqual([]);

  state.failNext = true;
  await page.getByRole("button", { name: "member@example.com 삭제" }).click();
  await dialog.getByRole("button", { name: "삭제", exact: true }).click();
  await expect(page.getByRole("alert").filter({ hasText: "member@example.com 계정을 삭제하지 못했습니다." })).toBeVisible();
  await expect(page.getByRole("cell", { name: "member@example.com", exact: true })).toBeVisible();

  await page.getByRole("button", { name: "member@example.com 삭제" }).click();
  await dialog.getByRole("button", { name: "삭제", exact: true }).click();
  await expect(page.getByRole("cell", { name: "member@example.com", exact: true })).toHaveCount(0);
  await expect(page.getByTestId("admin-user-counts")).toHaveText("승인 대기 2명, 전체 3명");
});

test("other accounts and visitors see neither the link nor the list", async ({ page }) => {
  const state = await signIn(page, "member@example.com");
  await page.goto("/admin");
  await expect(page.getByText("관리자 계정으로 로그인해야 볼 수 있습니다.")).toBeVisible();
  await expect(page.locator("header").getByText("member@example.com", { exact: true })).toBeVisible();
  await expect(page.locator("header").getByRole("link", { name: "사용자 관리" })).toHaveCount(0);
  await expect(page.locator("main").getByRole("button", { name: "로그인", exact: true })).toHaveCount(0);
  await page.locator("header").getByRole("button", { name: "로그아웃" }).click();
  await expect(page.locator("main").getByRole("button", { name: "로그인", exact: true })).toBeEnabled();
  expect(state.calls).toEqual([]);
});

for (const width of [390, 1000, 1280, 1440]) {
  test(`the admin page and the longer menu fit at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await signIn(page, "admin", "en");
    await page.goto("/admin");
    await expect(page.getByRole("button", { name: "Approve first-request@example.com" })).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole("button", { name: "Delete first-request@example.com" })).toBeInViewport({ ratio: 1 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    if (width < 1000) return;
    // Compared with a visitor's menu the third entry in the last group must not make the header taller.
    const headerHeight = () => page.locator("header").evaluate((header) => header.getBoundingClientRect().height);
    const adminHeight = await headerHeight();
    await expect(page.getByRole("navigation", { name: "Primary navigation" }).getByRole("link")).toHaveCount(13);
    const clipped = await page.locator(".primary-navigation a").evaluateAll((links) => {
      const boxes = links.map((link) => link.getBoundingClientRect());
      return boxes.some((box, i) => box.left < 0 || box.right > window.innerWidth + 0.5
        || boxes.some((other, k) => k > i && box.left < other.right - 0.5 && other.left < box.right - 0.5
          && box.top < other.bottom - 0.5 && other.top < box.bottom - 0.5));
    });
    expect(clipped).toBe(false);
    await page.locator("header").getByRole("button", { name: "Logout" }).click();
    await expect(page.getByRole("navigation", { name: "Primary navigation" }).getByRole("link")).toHaveCount(12);
    expect(adminHeight - await headerHeight()).toBeLessThan(2);
  });
}

test("the login form explains the attempt limit in the selected language", async ({ page }) => {
  await mockApi(page);
  await page.addInitScript(() => localStorage.setItem("lang", "en"));
  let status = 401;
  await page.route("**/api/auth/login", (route) => route.fulfill({
    status, headers: status === 429 ? { "retry-after": "900" } : {}, json: { detail: "한국어 안내" },
  }));
  await page.goto("/cost");
  await page.locator("header").getByRole("button", { name: "Login", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Login" });
  await dialog.locator("input").first().fill("admin");
  await dialog.locator("input[type=password]").fill("1234");
  for (const [code, message] of [
    [401, "Invalid username or password"], [403, "Account pending approval. Please wait for admin approval."],
    [429, "Too many login attempts. Try again in 15 minutes."], [503, "Unable to log in right now. Try again in a moment."],
  ] as const) {
    status = code;
    await dialog.getByRole("button", { name: "Login", exact: true }).click();
    await expect(dialog.getByRole("alert")).toHaveText(message);
  }
  await dialog.getByRole("button", { name: "Don't have an account?" }).click();
  await expect(dialog.getByText("Use at least 8 characters.")).toBeVisible();
  await expect(dialog.locator("input[type=password]")).toHaveAttribute("minlength", "8");
});
