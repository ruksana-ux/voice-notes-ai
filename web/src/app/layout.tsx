import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { ClerkProvider } from "@clerk/nextjs";
import "./globals.css";

export const dynamic = "force-dynamic";

const DEV_AUTH_BYPASS =
  process.env.NEXT_PUBLIC_DEV_BYPASS_AUTH === "true";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Vocalis — Executive Command Center",
  description:
    "B2B meeting intelligence: diarized transcripts, verified decisions, contradiction alerts and cross-meeting AI memory.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  const shell = (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full">{children}</body>
    </html>
  );

  // Local development without Clerk keys: the backend still enforces
  // DEV_BYPASS_AUTH, so the dashboard can render its org-scoped data.
  if (DEV_AUTH_BYPASS) {
    return shell;
  }

  return <ClerkProvider>{shell}</ClerkProvider>;
}
