import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import { DemoBanner } from "@/components/demo-banner";
import { Providers } from "@/components/providers";
import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";
import { OPEN_GRAPH, siteOrigin } from "@/lib/metadata";

// Inter (SIL Open Font License), self-hosted by next/font at build time.
const inter = Inter({
  variable: "--font-inter",
  subsets: ["latin"],
  display: "swap",
});

export const metadata: Metadata = {
  metadataBase: siteOrigin(),
  title: "Marketplace · Secondhand marketplace demo",
  description:
    "A portfolio demo of a secondhand marketplace: listings, chat, offers, and a simulated checkout. Nothing is for sale.",
  // No title here: each page's own is used. The picture is opengraph-image.jpg.
  openGraph: OPEN_GRAPH,
  twitter: { card: "summary_large_image" },
  // A demo must not turn up when people search for real items.
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  themeColor: "#ffffff",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${inter.variable} h-full`}>
      <body className="flex min-h-full flex-col">
        <a
          href="#content"
          className="sr-only z-30 rounded-sm bg-surface px-4 py-3 text-small font-medium text-accent shadow-lg focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
        >
          Skip to content
        </a>
        <DemoBanner />
        <Providers>
          <SiteHeader />
          {/* Skip-link target. Pages render their own <main> inside. At least one screen tall,
              so the footer starts below the fold and does not jump when data loads. */}
          <div id="content" tabIndex={-1} className="flex min-h-dvh flex-1 flex-col outline-none">
            {children}
          </div>
          <SiteFooter />
        </Providers>
      </body>
    </html>
  );
}
