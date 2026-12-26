import type { ReactNode } from "react";
import { Link } from "react-router-dom";

interface LayoutProps {
  children: ReactNode;
}

export function Layout({ children }: LayoutProps) {
  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-4 sm:px-6">
          <Link to="/" className="group flex items-baseline gap-2.5">
            <span className="text-lg font-bold tracking-tight text-slate-900 group-hover:text-sky-700">
              TrustTrace
            </span>
            <span className="hidden text-xs font-medium text-slate-500 sm:inline">
              Evidence-Based Opportunity Verification
            </span>
          </Link>
          <nav aria-label="Primary navigation" className="no-print flex items-center gap-4 text-sm">
            <Link
              to="/"
              className="rounded-md bg-slate-900 px-3 py-1.5 font-medium text-white transition hover:bg-slate-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900"
            >
              New Investigation
            </Link>
          </nav>
        </div>
      </header>

      <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-6 sm:px-6 sm:py-8">
        {children}
      </main>

      <footer className="mt-8 border-t border-slate-200 bg-white">
        <div className="mx-auto max-w-5xl px-4 py-4 text-xs leading-relaxed text-slate-500 sm:px-6">
          <strong className="font-medium text-slate-700">Scope &amp; Limitations:</strong>{" "}
          TrustTrace connects submitted claims to independently retrieved sources and highlights
          inconsistencies and uncertainty. It cannot guarantee an opportunity is safe, cannot bypass
          logins, CAPTCHAs, or WAF blocks, and never treats missing search results as proof of fraud.
        </div>
      </footer>
    </div>
  );
}
