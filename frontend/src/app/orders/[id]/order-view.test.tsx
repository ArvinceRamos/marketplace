import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, expect, test, vi } from "vitest";

const apiFetch = vi.fn();
vi.mock("@/lib/api", () => ({
  apiFetch: (...args: unknown[]) => apiFetch(...args),
  ApiError: class extends Error {},
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

import type { OrderDetail } from "@/lib/orders";
import { OrderView } from "./order-view";

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute("open", "");
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute("open");
  };
});

afterEach(() => {
  cleanup();
  apiFetch.mockReset();
});

const request = {
  id: "o1",
  role: "selling",
  status: "requested",
  title: "Phone",
  cover_thumb_url: null,
  listing_id: "l1",
  other_user: { username: "ana", display_name: "Ana", avatar_url: null },
  fulfilment: "meetup",
  payment_method: "cash",
  total_centavos: 100_000,
  item_price_centavos: 100_000,
  shipping_fee_centavos: 0,
  buyer_fee_centavos: 0,
  created_at: "2026-12-24T00:00:00Z",
  accept_by: "2026-12-25T00:00:00Z",
  buyer_record: {
    rating_average: 4.5,
    rating_count: 2,
    completed_orders: 1,
    backed_out: 2,
    member_since: "2026-10-01T00:00:00Z",
  },
  conversation_id: "c1",
  handover_code: null,
  shipment: null,
  my_review: null,
  their_review: null,
  dispute: null,
  actions: ["accept", "decline"],
} as unknown as OrderDetail;

test("seller sees the buyer's record and confirms before accepting", async () => {
  apiFetch.mockResolvedValue(request);
  render(<OrderView id="o1" />);
  expect(await screen.findByText("Needs your answer")).toBeTruthy();
  const about = within(screen.getByRole("region", { name: "About Ana" }));
  expect(about.getByText("4.5 ★ (2 reviews)")).toBeTruthy();
  expect(about.getByText("Backed out of 2 accepted orders")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Open chat" }).getAttribute("href")).toBe("/inbox/c1");

  fireEvent.click(screen.getByRole("button", { name: "Accept" }));
  expect(apiFetch).not.toHaveBeenCalledWith("/orders/o1/accept", expect.anything());
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText(/Other requests for it are declined/)).toBeTruthy();
  fireEvent.click(dialog.getByRole("button", { name: "Accept" }));
  await waitFor(() =>
    expect(apiFetch).toHaveBeenCalledWith("/orders/o1/accept", { method: "POST", body: undefined }),
  );
});

test("a buyer testing alone can answer for the demo seller", async () => {
  apiFetch.mockResolvedValue({
    ...request,
    role: "buying",
    buyer_record: null,
    actions: ["cancel", "demo_accept"],
  });
  render(<OrderView id="o1" />);
  expect(await screen.findByRole("button", { name: "Cancel request" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Accept as seller (demo)" }));
  await waitFor(() =>
    expect(apiFetch).toHaveBeenCalledWith("/demo/orders/o1/accept", {
      method: "POST",
      body: undefined,
    }),
  );
});
