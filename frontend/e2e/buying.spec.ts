// The promise of the marketplace: an item leaves the listings only when the seller agrees
// or a payment goes through. Each test puts its item back on sale at the end.
import { expect, test } from "@playwright/test";
import { enterAs, expectListing, listingId, pressAndConfirm } from "./helpers";

// Found by this test: the login worked, but the visitor stayed on the login page.
test("a guest who presses Buy logs in and lands on the checkout", async ({ page, request }) => {
  const id = await listingId(request, "thrift_ni_joy", "White sneakers, EU 38");
  await page.goto(`/listing/${id}`);
  await page.getByRole("link", { name: "Buy", exact: true }).first().click();
  await expect(page).toHaveURL(/\/login\?next=/);
  await page.getByRole("button", { name: "Continue as buyer" }).click();
  await expect(page).toHaveURL(new RegExp(`/checkout/${id}`));
  await expect(page.getByRole("button", { name: "Continue to payment" })).toBeEnabled();
});

test("cash: the item stays listed until the seller accepts", async ({ browser, request }) => {
  const id = await listingId(request, "thrift_ni_joy", "White sneakers, EU 38");
  // Two people, each in their own browser.
  const buyer = await (await browser.newContext()).newPage();
  const seller = await (await browser.newContext()).newPage();

  await enterAs(buyer, "buyer");
  await buyer.goto(`/checkout/${id}`);
  await buyer.getByRole("radio", { name: /Cash at the meetup/ }).check();
  await buyer.getByRole("button", { name: "Send request to seller" }).click();
  await expect(buyer.getByText("Waiting for the seller", { exact: true })).toBeVisible();
  await expect(buyer.getByRole("heading", { name: "Your handover code" })).toBeHidden();
  await expectListing(request, id, "active");
  const orderUrl = buyer.url();

  // The seller finds it in their orders, sees who is asking, and accepts.
  await enterAs(seller, "seller");
  const row = seller.getByRole("link", { name: /White sneakers, EU 38/ }).first();
  await expect(row).toContainText("Needs your answer");
  await row.click();
  await expect(seller).toHaveURL(orderUrl);
  await expect(seller.getByRole("heading", { name: "About Rina Bautista" })).toBeVisible();
  await pressAndConfirm(seller, "Accept");
  await expect(seller.getByText("Confirmed", { exact: true })).toBeVisible();
  await expectListing(request, id, "reserved");

  // The buyer's open page notices by itself. Only the buyer sees the code.
  await expect(buyer.getByRole("heading", { name: "Your handover code" })).toBeVisible();
  await expect(seller.getByRole("heading", { name: "Your handover code" })).toBeHidden();

  await pressAndConfirm(seller, "Cancel order");
  await expect(seller.getByText("Cancelled by the seller.")).toBeVisible();
  await expectListing(request, id, "active");
});

test("online: paying reserves the item, and declining refunds the buyer", async ({
  browser,
  request,
}) => {
  const id = await listingId(request, "thrift_ni_joy", "Denim jacket, size M");
  const buyer = await (await browser.newContext()).newPage();
  const seller = await (await browser.newContext()).newPage();

  await enterAs(buyer, "buyer");
  await buyer.goto(`/checkout/${id}`);
  await buyer.getByRole("button", { name: "Continue to payment" }).click();
  await expect(buyer.getByText("Simulated payment provider")).toBeVisible();
  await expectListing(request, id, "active"); // an unpaid checkout holds nothing
  await buyer.getByRole("button", { name: "Simulate successful payment" }).click();
  await expect(buyer.getByText(/the item is reserved for you/)).toBeVisible();
  await expectListing(request, id, "reserved");

  await enterAs(seller, "seller");
  await seller.goto(buyer.url());
  await pressAndConfirm(seller, "Decline");
  await expect(seller.getByText(/The buyer was refunded in full/)).toBeVisible();
  await expect(buyer.getByText(/You were refunded in full/)).toBeVisible();
  await expectListing(request, id, "active");

  await buyer.goto("/wallet");
  await expect(buyer.getByText("Refund: Denim jacket, size M").first()).toBeVisible();
});

test("a visitor alone can accept for a demo seller", async ({ page, request }) => {
  const id = await listingId(request, "migs_gadgets", "Android phone 256GB, black");
  await enterAs(page, "buyer");
  await page.goto(`/checkout/${id}`);
  await page.getByRole("radio", { name: /Delivery/ }).check();
  await page.getByRole("button", { name: "Continue to payment" }).click();
  await page.getByRole("button", { name: "Simulate successful payment" }).click();
  await page.getByRole("button", { name: "Accept as seller (demo)" }).click();
  await expect(page.getByText("Waiting for the seller to ship.")).toBeVisible();
  await expectListing(request, id, "reserved");

  await pressAndConfirm(page, "Cancel order");
  await expect(page.getByText(/You were refunded in full/)).toBeVisible();
  await expectListing(request, id, "active");
});
