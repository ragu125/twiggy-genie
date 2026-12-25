import React from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowRight,
  Bot,
  Lock,
  Moon,
  Plug,
  ShieldCheck,
  Sparkles,
  Sun,
  UtensilsCrossed,
  Zap,
} from 'lucide-react';
import { useTheme } from '../context/ThemeContext';

const FEATURES = [
  {
    icon: ShieldCheck,
    title: 'Deterministic Guardrails',
    desc: 'Diet (Veg, Jain, Eggetarian, Non-Veg), allergens, spending limits, and restaurant open status enforced in the backend — never just by a prompt.',
  },
  {
    icon: Plug,
    title: 'Official MCP Server (/mcp)',
    desc: 'Connect any MCP-compatible AI assistant over Streamable HTTP with per-user Bearer JWT authentication and all 8 mandatory tools.',
  },
  {
    icon: Bot,
    title: 'Genie AI Web Agent',
    desc: 'Gemini 2.5 Flash + LangGraph calling the real /mcp protocol with live SSE streaming, visible tool traces, and persistent multi-turn memory.',
  },
  {
    icon: Lock,
    title: 'Zero Silent Orders',
    desc: 'Single-use expiring confirmation tokens bound to user & cart version — plus a distinct two-step approval gate for orders above ₹2,000.',
  },
  {
    icon: UtensilsCrossed,
    title: '120 Restaurants · 3,000 Dishes',
    desc: 'Real catalog across Bengaluru, Chennai, Delhi, Hyderabad, Mumbai, and Pune with spice levels 0–5, Jain tags, and sanitized untrusted text.',
  },
  {
    icon: Zap,
    title: 'Exact Paise & IST Hours',
    desc: 'Integer paise accounting, Haversine/locality ETA, timezone-aware Asia/Kolkata overnight hours, and deterministic order lifecycle tracking.',
  },
];

export const LandingPage: React.FC = () => {
  const { theme, toggleTheme } = useTheme();

  return (
    <div className="min-h-screen bg-[#FAFAFA] text-zinc-900 dark:bg-[#0F1115] dark:text-zinc-100">
      <header className="sticky top-0 z-20 border-b border-zinc-200/80 bg-white/90 backdrop-blur-md dark:border-zinc-800/80 dark:bg-[#0F1115]/90">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between px-4 sm:px-6">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-amber-500 text-white shadow-soft">
              <Sparkles className="h-5 w-5" />
            </div>
            <span className="text-lg font-extrabold tracking-tight">
              Twiggy <span className="text-brand-500">Genie</span>
            </span>
          </div>
          <div className="flex items-center gap-2">
            <Link
              to="/mcp-connect"
              className="hidden rounded-xl px-3.5 py-2 text-sm font-semibold text-zinc-600 hover:bg-zinc-100 sm:inline-flex dark:text-zinc-300 dark:hover:bg-zinc-800"
            >
              MCP & Docs
            </Link>
            <button
              type="button"
              onClick={toggleTheme}
              className="rounded-xl p-2 text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"
              aria-label="Toggle dark mode"
            >
              {theme === 'dark' ? <Sun className="h-5 w-5" /> : <Moon className="h-5 w-5" />}
            </button>
            <Link
              to="/auth"
              className="rounded-xl bg-brand-500 px-4 py-2 text-sm font-bold text-white shadow-sm transition hover:bg-brand-600"
            >
              Sign In
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 pb-16 pt-12 sm:px-6 lg:pt-20">
        {/* Hero */}
        <section className="mx-auto max-w-3xl text-center">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-orange-100 px-3.5 py-1 text-xs font-bold text-brand-700 dark:bg-brand-950/60 dark:text-brand-300">
            <Sparkles className="h-3.5 w-3.5" />
            Safety-First AI Food Delivery · MCP Native
          </span>
          <h1 className="mt-5 text-4xl font-extrabold tracking-tight sm:text-5xl lg:text-6xl">
            Order smarter with{' '}
            <span className="bg-gradient-to-r from-brand-500 to-amber-500 bg-clip-text text-transparent">
              verified AI safety.
            </span>
          </h1>
          <p className="mx-auto mt-5 max-w-2xl text-base text-zinc-600 sm:text-lg dark:text-zinc-400">
            Browse 120 restaurants and 3,000 dishes, chat live with Genie powered by Gemini & LangGraph, or connect your own MCP assistant to{' '}
            <code className="rounded bg-zinc-200/70 px-1.5 py-0.5 font-mono text-sm dark:bg-zinc-800">/mcp</code>.
          </p>
          <div className="mt-8 flex flex-col items-center justify-center gap-3 sm:flex-row">
            <Link
              to="/auth"
              className="inline-flex w-full items-center justify-center gap-2 rounded-2xl bg-gradient-to-r from-brand-500 to-amber-500 px-7 py-3.5 text-sm font-extrabold text-white shadow-soft transition hover:brightness-105 sm:w-auto"
            >
              Get Started
              <ArrowRight className="h-4 w-4" />
            </Link>
            <Link
              to="/mcp-connect"
              className="inline-flex w-full items-center justify-center gap-2 rounded-2xl border border-zinc-300 bg-white px-7 py-3.5 text-sm font-bold text-zinc-800 transition hover:border-brand-300 hover:bg-orange-50 sm:w-auto dark:border-zinc-700 dark:bg-[#171A21] dark:text-zinc-100 dark:hover:border-brand-600"
            >
              <Plug className="h-4 w-4 text-brand-500" />
              MCP Connect & API Docs
            </Link>
          </div>
        </section>

        {/* Metrics bar */}
        <section className="mx-auto mt-14 grid max-w-4xl grid-cols-2 gap-4 sm:grid-cols-4">
          {[
            { value: '120', label: 'Seeded Restaurants' },
            { value: '3,000', label: 'Canonical Dishes' },
            { value: '8', label: 'Mandatory MCP Tools' },
            { value: '2-Step', label: 'Guard Above ₹2,000' },
          ].map((stat) => (
            <div
              key={stat.label}
              className="rounded-2xl border border-zinc-200 bg-white p-4 text-center shadow-sm dark:border-zinc-800 dark:bg-[#171A21]"
            >
              <p className="text-2xl font-extrabold text-brand-600 dark:text-brand-400">
                {stat.value}
              </p>
              <p className="mt-0.5 text-xs font-medium text-zinc-500 dark:text-zinc-400">
                {stat.label}
              </p>
            </div>
          ))}
        </section>

        {/* Features */}
        <section className="mt-16 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map(({ icon: Icon, title, desc }) => (
            <div
              key={title}
              className="rounded-3xl border border-zinc-200 bg-white p-6 shadow-card transition hover:border-brand-300 dark:border-zinc-800 dark:bg-[#171A21] dark:hover:border-brand-700"
            >
              <div className="mb-4 inline-flex rounded-2xl bg-orange-50 p-3 text-brand-600 dark:bg-brand-950/50 dark:text-brand-400">
                <Icon className="h-5 w-5" />
              </div>
              <h2 className="text-base font-extrabold text-zinc-900 dark:text-white">{title}</h2>
              <p className="mt-2 text-sm leading-relaxed text-zinc-600 dark:text-zinc-400">
                {desc}
              </p>
            </div>
          ))}
        </section>
      </main>
    </div>
  );
};
