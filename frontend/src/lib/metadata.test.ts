import { expect, test } from "vitest";
import type { ListingDetail, PublicProfile } from "./catalog-types";
import {
  categoryMetadata,
  clip,
  listingMetadata,
  searchMetadata,
  sellerMetadata,
  siteOrigin,
} from "./metadata";

const listing = {
  title: "Road bike, size M",
  price_centavos: 1_250_000,
  condition: "lightly_used",
  status: "active",
  city: { id: 1, slug: "iloilo-city", name: "Iloilo City" },
  description: "Aluminum frame.\n\nNew   tires.",
  images: [
    { id: "i", position: 0, full_url: "https://x.test/a.webp", thumb_url: "t", width: 1200, height: 1500 },
  ],
} as unknown as ListingDetail;

test("a listing preview shows its price, its first photo, and that it is a demo", () => {
  const m = listingMetadata(listing);
  expect(m.title).toBe("Road bike, size M, ₱12,500 · Marketplace");
  expect(m.description).toBe(
    "₱12,500 · Lightly used · Iloilo City. Portfolio demo, not really for sale. Aluminum frame. New tires.",
  );
  expect(m.openGraph?.images).toEqual([
    { url: "https://x.test/a.webp", width: 1200, height: 1500, alt: "Road bike, size M" },
  ]);
});

test("a sold item says so; without photos the site picture is inherited", () => {
  const m = listingMetadata({ ...listing, status: "sold", images: [], description: "" });
  expect(m.description).toMatch(/^Sold · ₱12,500 .*for sale\.$/);
  expect(m).not.toHaveProperty("openGraph");
});

test("seller, category, and search titles", () => {
  const seller = {
    username: "thrift_ni_joy",
    display_name: "Joy Dizon",
    bio: null,
    city: null,
    active_listing_count: 1,
  } as unknown as PublicProfile;
  expect(sellerMetadata(seller)).toEqual({
    title: "Joy Dizon (@thrift_ni_joy) · Marketplace",
    description: "1 item listed. Fictional demo seller.",
  });
  expect(sellerMetadata({ ...seller, display_name: null }).title).toBe("@thrift_ni_joy · Marketplace");
  expect(categoryMetadata({ id: 1, slug: "fashion", name: "Fashion" }).title).toBe(
    "Fashion · Marketplace",
  );
  expect(searchMetadata(undefined).title).toBe("Search · Marketplace");
  expect(searchMetadata("bike").title).toBe("“bike” · Marketplace");
});

test("long text is cut at a word and never inside an emoji", () => {
  expect(clip("one two three four", 12)).toBe("one two…");
  expect(clip("🚲🚲🚲🚲", 3)).toBe("🚲🚲…");
  expect(clip("short", 10)).toBe("short");
});

test("preview addresses use the live domain, or localhost", () => {
  expect(siteOrigin("shop.example").href).toBe("https://shop.example/");
  expect(siteOrigin("").href).toBe("http://localhost:3100/");
});
