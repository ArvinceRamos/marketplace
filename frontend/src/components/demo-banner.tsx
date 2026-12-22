import Link from "next/link";
import { REPO_URL } from "@/lib/site";

/** On every page: this is a portfolio project, so nobody mistakes it for a real shop. */
export function DemoBanner() {
  return (
    <aside aria-label="About this site" className="bg-ink-950 text-white">
      <p className="container-page py-2 text-center text-caption sm:text-small">
        <strong className="font-semibold">Portfolio demo.</strong> Nothing here is for sale: people,
        items, and payments are fictional.{" "}
        <Link href="/login" className="whitespace-nowrap underline underline-offset-2">
          Try a demo account
        </Link>{" "}
        ·{" "}
        <a href={REPO_URL} className="whitespace-nowrap underline underline-offset-2">
          View the code
        </a>
      </p>
    </aside>
  );
}
