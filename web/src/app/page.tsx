import Link from "next/link";
import { SignInButton, SignUpButton, Show } from "@clerk/nextjs";
import {
  ArrowRight,
  AudioLines,
  BadgeCheck,
  BrainCircuit,
  ShieldCheck,
  Sparkles,
  TriangleAlert,
} from "lucide-react";

export const dynamic = "force-dynamic";

const DEV_AUTH_BYPASS =
  process.env.NEXT_PUBLIC_DEV_BYPASS_AUTH === "true";

const features = [
  {
    icon: AudioLines,
    title: "Diarized meeting capture",
    body: "WaveSurfer playback, live utterance highlighting and clickable decision timestamps.",
  },
  {
    icon: BadgeCheck,
    title: "Human-verified decisions",
    body: "Every commitment is verifiable, speaker-resolved and backed by audio proof.",
  },
  {
    icon: TriangleAlert,
    title: "Contradiction intelligence",
    body: "Detect reversals and recurring blockers across meetings before they cost you.",
  },
  {
    icon: BrainCircuit,
    title: "Cross-meeting AI memory",
    body: "Ask natural-language questions scoped to your org with inline audio citations.",
  },
  {
    icon: ShieldCheck,
    title: "B2B privacy controls",
    body: "Zero-data-retention, configurable retention windows and trimmed client share links.",
  },
  {
    icon: Sparkles,
    title: "B2B2C client portal",
    body: "Share verified decisions and contradiction alerts without exposing transcripts.",
  },
];

export default function Home() {
  return (
    <main className="relative flex min-h-screen flex-col overflow-hidden">
      <header className="mx-auto flex w-full max-w-6xl items-center justify-between px-6 py-6">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-500/20 ring-1 ring-indigo-400/40">
            <AudioLines className="h-5 w-5 text-indigo-300" />
          </div>
          <span className="text-lg font-semibold tracking-tight text-slate-100">
            Vocalis
          </span>
        </div>

        <nav className="flex items-center gap-3 text-sm">
          {DEV_AUTH_BYPASS ? (
            <Link
              href="/dashboard"
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-500 px-4 py-2 font-medium text-white transition hover:bg-indigo-400"
            >
              Open command center
              <ArrowRight className="h-4 w-4" />
            </Link>
          ) : (
            <>
              <Show when="signed-in">
                <Link
                  href="/dashboard"
                  className="inline-flex items-center gap-2 rounded-lg bg-indigo-500 px-4 py-2 font-medium text-white transition hover:bg-indigo-400"
                >
                  Open command center
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </Show>
              <Show when="signed-out">
                <SignInButton>
                  <button className="rounded-lg border border-slate-700 px-4 py-2 font-medium text-slate-200 transition hover:border-slate-500 hover:text-white">
                    Sign in
                  </button>
                </SignInButton>
                <SignUpButton>
                  <button className="rounded-lg bg-indigo-500 px-4 py-2 font-medium text-white transition hover:bg-indigo-400">
                    Get started
                  </button>
                </SignUpButton>
              </Show>
            </>
          )}
        </nav>
      </header>

      <section className="mx-auto flex w-full max-w-6xl flex-1 flex-col justify-center px-6 py-16">
        <div className="max-w-3xl">
          <span className="inline-flex items-center gap-2 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-3 py-1 text-xs font-medium text-indigo-300">
            <Sparkles className="h-3.5 w-3.5" />
            B2B meeting intelligence, grounded in audio
          </span>
          <h1 className="mt-6 text-4xl font-semibold tracking-tight text-white sm:text-6xl">
            The executive command center for what your meetings actually decided.
          </h1>
          <p className="mt-6 max-w-2xl text-lg leading-relaxed text-slate-400">
            Vocalis turns recordings into verified decisions, contradiction alerts and
            cross-meeting memory — then lets you share only what clients are allowed to see.
          </p>
          <div className="mt-8 flex flex-wrap items-center gap-3">
            {DEV_AUTH_BYPASS ? (
              <Link
                href="/dashboard"
                className="inline-flex items-center gap-2 rounded-xl bg-indigo-500 px-5 py-3 text-sm font-semibold text-white transition hover:bg-indigo-400"
              >
                Enter dashboard
                <ArrowRight className="h-4 w-4" />
              </Link>
            ) : (
              <>
                <Show when="signed-in">
                  <Link
                    href="/dashboard"
                    className="inline-flex items-center gap-2 rounded-xl bg-indigo-500 px-5 py-3 text-sm font-semibold text-white transition hover:bg-indigo-400"
                  >
                    Enter dashboard
                    <ArrowRight className="h-4 w-4" />
                  </Link>
                </Show>
                <Show when="signed-out">
                  <SignUpButton>
                    <button className="inline-flex items-center gap-2 rounded-xl bg-indigo-500 px-5 py-3 text-sm font-semibold text-white transition hover:bg-indigo-400">
                      Start free
                      <ArrowRight className="h-4 w-4" />
                    </button>
                  </SignUpButton>
                </Show>
              </>
            )}
            <span className="text-sm text-slate-500">
              Clerk B2B auth · Organization-scoped by default
            </span>
          </div>
        </div>

        <div className="mt-16 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {features.map((feature) => (
            <div
              key={feature.title}
              className="rounded-2xl border border-slate-800/80 bg-slate-900/40 p-5 backdrop-blur"
            >
              <feature.icon className="h-5 w-5 text-indigo-300" />
              <h3 className="mt-3 text-sm font-semibold text-slate-100">
                {feature.title}
              </h3>
              <p className="mt-1.5 text-sm leading-relaxed text-slate-400">
                {feature.body}
              </p>
            </div>
          ))}
        </div>
      </section>

      <footer className="border-t border-slate-800/70 py-6 text-center text-xs text-slate-500">
        Vocalis · Deepgram Nova-3 diarization · Cloudinary audio · pgvector memory
      </footer>
    </main>
  );
}
