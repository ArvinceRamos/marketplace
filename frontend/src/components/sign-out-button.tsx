"use client";

import { useRouter } from "next/navigation";
import { Button, type ButtonVariant } from "@/components/ui/button";
import { createClient } from "@/lib/supabase/client";

export function SignOutButton({
  variant = "ghost",
  className = "",
}: {
  variant?: ButtonVariant;
  className?: string;
}) {
  const router = useRouter();

  async function signOut() {
    // This device only: demo accounts are shared, and signing out everywhere would
    // log other visitors out too.
    await createClient().auth.signOut({ scope: "local" });
    router.replace("/login");
    router.refresh();
  }

  return (
    <Button variant={variant} onClick={signOut} className={className}>
      Log out
    </Button>
  );
}
