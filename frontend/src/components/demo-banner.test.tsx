import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import { DemoBanner } from "./demo-banner";

afterEach(cleanup);

test("says nothing is for sale and links to the demo login", () => {
  render(<DemoBanner />);
  expect(screen.getByRole("complementary").textContent).toMatch(/Nothing here is for sale/);
  expect(screen.getByRole("link", { name: "Try a demo account" }).getAttribute("href")).toBe("/login");
});
