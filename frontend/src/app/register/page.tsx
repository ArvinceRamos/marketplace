import type { Metadata } from "next";
import { Page } from "@/components/ui/layout";
import { TextLink } from "@/components/ui/text-link";
import { SIGNUPS_OPEN } from "@/lib/site";
import { RegisterForm } from "./register-form";

export const metadata: Metadata = { title: "Create account · Marketplace" };

export default function RegisterPage() {
  if (!SIGNUPS_OPEN) {
    return (
      <Page title="Sign-ups are closed" width="narrow">
        <p className="text-body text-fg-muted">
          This is a portfolio demo, so it doesn&rsquo;t collect new accounts. You can try everything
          with a <TextLink href="/login">demo account</TextLink>.
        </p>
      </Page>
    );
  }
  return (
    <Page title="Create an account" width="narrow">
      <RegisterForm />
      <p className="text-small text-fg-muted">
        Already have an account? <TextLink href="/login">Log in</TextLink>
      </p>
    </Page>
  );
}
