import { expect, type APIRequestContext, type Page } from "@playwright/test";
import { API_URL } from "./settings";

type Role = "buyer" | "seller" | "moderator";

/** Press the demo button a visitor would press. */
export async function enterAs(page: Page, role: Role) {
  await page.goto("/login");
  await page.getByRole("button", { name: `Continue as ${role}` }).click();
  await expect(page).not.toHaveURL(/\/login/);
}

/** A demo seller's listing by its title. Fails with a hint when an earlier run left it reserved. */
export async function listingId(api: APIRequestContext, seller: string, title: string) {
  const res = await api.get(`${API_URL}/api/v1/profiles/${seller}/listings`);
  const { items } = (await res.json()) as { items: { id: string; title: string }[] };
  const found = items.find((i) => i.title === title);
  expect(found, `"${title}" is not for sale. Reload the demo data (README).`).toBeTruthy();
  return found!.id;
}

/** What the database says, not a cached page. */
export async function expectListing(api: APIRequestContext, id: string, status: string) {
  await expect
    .poll(async () => (await (await api.get(`${API_URL}/api/v1/listings/${id}`)).json()).status)
    .toBe(status);
}

/** Press an action, then the same button in the "are you sure" dialog. */
export async function pressAndConfirm(page: Page, action: string, confirm = action) {
  await page.getByRole("button", { name: action, exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: confirm, exact: true }).click();
}

/** The page fits: nothing makes a phone scroll sideways. */
export async function expectNoSidewaysScroll(page: Page) {
  const extra = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(extra).toBe(0);
}
