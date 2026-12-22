import type { Metadata } from "next";
import { Suspense } from "react";
import { Page } from "@/components/ui/layout";
import { TextLink } from "@/components/ui/text-link";
import { DEMO_PASSWORD, SIGNUPS_OPEN } from "@/lib/site";
import { DemoLogin } from "./demo-login";
import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "Log in · Marketplace" };

export default function LoginPage() {
  return (
    <Page title="Log in" width="narrow">
      <Suspense>
        {DEMO_PASSWORD && <DemoLogin password={DEMO_PASSWORD} />}
        {DEMO_PASSWORD && <h2 className="border-t border-border pt-6 text-title">Use your own account</h2>}
        <LoginForm />
      </Suspense>
      {SIGNUPS_OPEN && (
        <p className="text-small text-fg-muted">
          New here? <TextLink href="/register">Create an account</TextLink>
        </p>
      )}
    </Page>
  );
}
