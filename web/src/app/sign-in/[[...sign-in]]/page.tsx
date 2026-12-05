import { redirect } from "next/navigation";
import { SignIn } from "@clerk/nextjs";

export const dynamic = "force-dynamic";

const DEV_AUTH_BYPASS =
  process.env.NEXT_PUBLIC_DEV_BYPASS_AUTH === "true";

export default function SignInPage() {
  // Local development without Clerk: go straight to the org-scoped dashboard.
  if (DEV_AUTH_BYPASS) {
    redirect("/dashboard");
  }

  return (
    <main className="flex min-h-screen items-center justify-center px-6 py-12">
      <SignIn />
    </main>
  );
}
