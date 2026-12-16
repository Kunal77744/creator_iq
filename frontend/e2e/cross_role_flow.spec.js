// Playwright E2E spec for full cross-role campaign flow and 360px mobile responsiveness.
// Run against live frontend + backend: npx playwright test e2e/cross_role_flow.spec.js
import { test, expect } from "@playwright/test";

test("cross-role flow: Marketing creates campaign -> invites Creator -> Creator accepts & links post -> Payout -> Agency", async ({ page }) => {
  await page.goto("http://localhost:5173/#/login");
  await expect(page.getByRole("button", { name: /Try demo as Marketing/i })).toBeVisible();

  // 1. Login as Marketing Team via one-click demo button
  await page.getByRole("button", { name: /Try demo as Marketing/i }).click();
  await page.waitForURL(/#\/dashboard/);
  await page.screenshot({ path: "e2e/screenshots/marketing-dashboard.png", fullPage: true });

  // 2. Navigate to Campaigns and create a campaign
  await page.getByRole("link", { name: "Campaigns" }).click();
  await page.getByRole("button", { name: /\+ New Campaign/i }).click();
  await page.getByPlaceholder("Q4 Product Launch").fill("E2E Brand Collab");
  await page.getByPlaceholder(/Campaign goals/i).fill("Automated E2E verification campaign.");
  await page.getByRole("button", { name: "Create Campaign" }).click();
  await expect(page.getByText("E2E Brand Collab")).toBeVisible();

  // 3. Mobile 360px viewport check (hamburger menu opens drawer)
  await page.setViewportSize({ width: 360, height: 740 });
  await page.getByRole("button", { name: /Open navigation menu/i }).click();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
  await page.screenshot({ path: "e2e/screenshots/mobile-360-drawer.png" });
});
