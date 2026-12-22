"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { FormAlert } from "@/components/ui/field";
import { authErrorMessage } from "@/lib/auth-errors";
import { safeNext } from "@/lib/safe-next";
import { DEMO_ACCOUNTS, type DemoAccount } from "@/lib/site";
import { createClient } from "@/lib/supabase/client";

/** One-click sign-in to the shared demo accounts. */
export function DemoLogin({ password }: { password: string }) {
  const router = useRouter();
  const next = useSearchParams().get("next");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function enter(account: DemoAccount) {
    setBusy(account.role);
    setError(null);
    const { auth } = createClient();
    // Switching roles: leave the old account first, so nothing of it stays on screen.
    await auth.signOut({ scope: "local" });
    const { error } = await auth.signInWithPassword({ email: account.email, password });
    setBusy(null);
    if (error) {
      setError(authErrorMessage(error));
      return;
    }
    // Someone who came from "Buy" goes back to it; otherwise to this role's best page.
    router.replace(safeNext(next, account.home));
    router.refresh();
  }

  return (
    <section aria-labelledby="demo-login-heading" className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <h2 id="demo-login-heading" className="text-title">
          Try the demo
        </h2>
        <p className="text-small text-fg-muted">
          No sign-up needed. These accounts are shared, so don&rsquo;t type anything personal.
        </p>
      </div>
      <FormAlert message={error} />
      <ul className="flex flex-col gap-2">
        {DEMO_ACCOUNTS.map((a) => (
          <li key={a.role}>
            <button
              type="button"
              onClick={() => void enter(a)}
              disabled={busy !== null}
              className="flex min-h-11 w-full flex-col rounded-md border border-border-strong bg-surface px-4 py-3 text-left hover:bg-ink-100 disabled:opacity-50"
            >
              <span className="text-small font-semibold text-accent">
                {busy === a.role ? "Opening…" : `Continue as ${a.role.toLowerCase()}`}
              </span>
              <span className="text-caption text-fg-muted">{a.about}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
