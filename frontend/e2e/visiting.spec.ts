import { expect, test } from "@playwright/test";
import { enterAs, expectNoSidewaysScroll, listingId } from "./helpers";

test("browse from the home page to a listing", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText(/Nothing here is for sale/)).toBeVisible();
  const card = page.getByRole("article").first();
  const title = await card.getByRole("heading").innerText();
  await card.getByRole("link").first().click();
  await expect(page).toHaveURL(/\/listing\//);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(title);
  await expect(page).toHaveTitle(new RegExp(`^${title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}, .* · Marketplace$`));
});

test("only the moderator can open the moderation pages", async ({ page }) => {
  await enterAs(page, "buyer");
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "Moderation" })).toBeVisible();
  await expect(page.getByText(/moderators only|only moderators/i)).toBeVisible();

  await enterAs(page, "moderator"); // switching roles without logging out
  await expect(page).toHaveURL(/\/admin/);
  await expect(page.getByText(/moderators only|only moderators/i)).toBeHidden();
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 375, height: 812 } });

  test("pages fit without scrolling sideways", async ({ page, request }) => {
    const id = await listingId(request, "thrift_ni_joy", "Leather satchel, brown");
    for (const path of ["/", `/listing/${id}`, "/search?q=bag", "/login"]) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
      await expectNoSidewaysScroll(page);
    }
    await enterAs(page, "seller"); // the header now has the unread badge
    await expect(page.getByRole("link", { name: /^Inbox, \d+ unread/ })).toBeVisible();
    await expect(page.getByRole("heading", { name: "In progress" })).toBeVisible();
    await expectNoSidewaysScroll(page);
  });
});
