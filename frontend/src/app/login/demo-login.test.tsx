import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

const signIn = vi.fn();
const signOut = vi.fn();
const open = vi.fn();
let query = "";
vi.mock("@/lib/supabase/client", () => ({
  createClient: () => ({ auth: { signInWithPassword: signIn, signOut } }),
}));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(query),
}));
vi.mock("@/lib/open-after-login", () => ({ openAfterLogin: (path: string) => open(path) }));

import { DemoLogin } from "./demo-login";

beforeEach(() => {
  query = "";
  signIn.mockReset().mockResolvedValue({ error: null });
  open.mockReset();
});
afterEach(cleanup);

test.each([
  ["buyer", "mama_rina@demo.test", "/orders"],
  ["seller", "thrift_ni_joy@demo.test", "/orders?role=selling"],
  ["moderator", "demo_moderator@demo.test", "/admin"],
])("signs in as the %s and opens a useful page", async (role, email, home) => {
  render(<DemoLogin password="pw" />);
  fireEvent.click(screen.getByRole("button", { name: new RegExp(`Continue as ${role}`) }));
  await waitFor(() => expect(open).toHaveBeenCalledWith(home));
  expect(signIn).toHaveBeenCalledWith({ email, password: "pw" });
  // Only this browser: the account is shared with other visitors.
  expect(signOut).toHaveBeenCalledWith({ scope: "local" });
});

test("returns to the page that asked for a login, never to another site", async () => {
  query = "next=/checkout/abc";
  const { unmount } = render(<DemoLogin password="pw" />);
  fireEvent.click(screen.getByRole("button", { name: /buyer/ }));
  await waitFor(() => expect(open).toHaveBeenCalledWith("/checkout/abc"));
  unmount();
  query = "next=https://evil.example";
  render(<DemoLogin password="pw" />);
  fireEvent.click(screen.getByRole("button", { name: /buyer/ }));
  await waitFor(() => expect(open).toHaveBeenLastCalledWith("/orders"));
});

test("shows a message when signing in fails", async () => {
  signIn.mockResolvedValue({ error: { code: "invalid_credentials" } });
  render(<DemoLogin password="pw" />);
  fireEvent.click(screen.getByRole("button", { name: /seller/ }));
  expect(await screen.findByText("Wrong email or password.")).toBeTruthy();
  expect(open).not.toHaveBeenCalled();
});
