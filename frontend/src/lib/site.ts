// Site-wide settings. All public by design (NEXT_PUBLIC_* values are in the browser bundle).

export const REPO_URL = "https://github.com/ArvinceRamos/marketplace";

/** Shown on the privacy page when set. */
export const CONTACT_EMAIL = process.env.NEXT_PUBLIC_CONTACT_EMAIL || null;

/** "closed" hides sign-up; also turn sign-ups off in the hosted Supabase project (that is the real lock). */
export const SIGNUPS_OPEN = process.env.NEXT_PUBLIC_SIGNUPS !== "closed";

/** The password of the shared demo accounts. Not a secret: every visitor may use them. */
export const DEMO_PASSWORD = process.env.NEXT_PUBLIC_DEMO_PASSWORD || null;

export type DemoAccount = {
  role: string;
  email: string;
  about: string;
  /** Where this role has something to look at right away. */
  home: string;
};

// Created by backend/scripts/seed_demo.py; keep the emails in step with it.
export const DEMO_ACCOUNTS: DemoAccount[] = [
  {
    role: "Buyer",
    email: "mama_rina@demo.test",
    about: "Orders on the way, a delivered item to confirm or dispute",
    home: "/orders",
  },
  {
    role: "Seller",
    email: "thrift_ni_joy@demo.test",
    about: "An order request to accept, a paid order to ship, an open dispute",
    home: "/orders?role=selling",
  },
  {
    role: "Moderator",
    email: "demo_moderator@demo.test",
    about: "Reports, disputes to decide, the audit log",
    home: "/admin",
  },
];
