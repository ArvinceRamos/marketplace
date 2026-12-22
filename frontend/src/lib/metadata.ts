// Page titles and link previews (Open Graph). Pages without their own preview picture
// inherit the site's (app/opengraph-image.jpg).
import type { Metadata } from "next";
import type { CategoryRef, ListingDetail, PublicProfile } from "@/lib/catalog-types";
import { CONDITION_LABELS, formatPrice } from "@/lib/format";

export const SITE_NAME = "Marketplace";
const DEMO_NOTE = "Portfolio demo, not really for sale.";

/** Shared by every page. Next.js fills in each page's own title and description. */
export const OPEN_GRAPH = { siteName: SITE_NAME, type: "website", locale: "en_PH" } as const;

/** Preview pictures need full addresses. Vercel sets the domain; it has no https://. */
export function siteOrigin(domain = process.env.VERCEL_PROJECT_PRODUCTION_URL): URL {
  return new URL(domain ? `https://${domain}` : "http://localhost:3100");
}

export const pageTitle = (name: string) => `${name} · ${SITE_NAME}`;

/** One line, cut at a word, for descriptions built from what users typed. */
export function clip(text: string, max: number): string {
  const line = text.replace(/\s+/g, " ").trim();
  const chars = Array.from(line); // whole characters, so an emoji is never cut in half
  if (chars.length <= max) return line;
  const cut = chars.slice(0, max - 1).join("");
  const space = cut.lastIndexOf(" ");
  return `${(space > max / 2 ? cut.slice(0, space) : cut).trimEnd()}…`;
}

const LISTING_STATUS: Partial<Record<ListingDetail["status"], string>> = {
  sold: "Sold",
  reserved: "Reserved",
  paused: "Paused",
};

export function listingMetadata(listing: ListingDetail): Metadata {
  const facts = [
    LISTING_STATUS[listing.status],
    formatPrice(listing.price_centavos),
    CONDITION_LABELS[listing.condition],
    listing.city.name,
  ].filter(Boolean);
  const cover = listing.images[0];
  return {
    title: pageTitle(`${listing.title}, ${formatPrice(listing.price_centavos)}`),
    description: [`${facts.join(" · ")}.`, DEMO_NOTE, clip(listing.description, 110)]
      .filter(Boolean)
      .join(" "),
    ...(cover && {
      openGraph: {
        ...OPEN_GRAPH,
        images: [
          { url: cover.full_url, width: cover.width, height: cover.height, alt: listing.title },
        ],
      },
    }),
  };
}

export function sellerMetadata(profile: PublicProfile): Metadata {
  const name = profile.display_name
    ? `${profile.display_name} (@${profile.username})`
    : `@${profile.username}`;
  const n = profile.active_listing_count;
  const facts = [`${n} item${n === 1 ? "" : "s"} listed`, profile.city?.name].filter(Boolean);
  return {
    title: pageTitle(name),
    description: [`${facts.join(" · ")}.`, clip(profile.bio ?? "", 110), "Fictional demo seller."]
      .filter(Boolean)
      .join(" "),
  };
}

export function categoryMetadata({ name }: CategoryRef): Metadata {
  return {
    title: pageTitle(name),
    description: `Browse ${name} on a demo of a secondhand marketplace for the Philippines. Nothing is really for sale.`,
  };
}

export function searchMetadata(q: string | undefined): Metadata {
  return { title: pageTitle(q ? `“${clip(q, 60)}”` : "Search") };
}
