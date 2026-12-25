import React, { useState } from 'react';
import { ShieldCheck, Sparkles, UtensilsCrossed } from 'lucide-react';
import { ApiError } from '../api/client';
import { useAuth } from '../context/AuthContext';
import type { DietType } from '../types/api';

const CITIES = ['Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune'];
const ALLERGENS = ['dairy', 'egg', 'gluten', 'peanut', 'shellfish', 'soy', 'tree_nut'];
const DIETS: { value: DietType; label: string }[] = [
  { value: 'veg', label: 'Vegetarian' },
  { value: 'jain', label: 'Jain' },
  { value: 'eggetarian', label: 'Eggetarian' },
  { value: 'nonveg', label: 'Non-Veg' },
];

export const AuthPage: React.FC = () => {
  const { login, signup, startEvalSession } = useAuth();
  const [mode, setMode] = useState<'login' | 'signup'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');
  const [city, setCity] = useState('Bengaluru');
  const [diet, setDiet] = useState<DietType>('veg');
  const [allergens, setAllergens] = useState<string[]>(['peanut']);
  const [budget, setBudget] = useState<string>('500');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const toggleAllergen = (item: string) => {
    setAllergens((prev) => (prev.includes(item) ? prev.filter((a) => a !== item) : [...prev, item]));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (mode === 'login') {
        await login(email, password);
      } else {
        await signup({
          email,
          password,
          full_name: fullName,
          city,
          diet,
          allergens,
          budget: budget ? Number(budget) : undefined,
        });
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Authentication failed.');
    } finally {
      setBusy(false);
    }
  };

  const handleQuickEval = async () => {
    setError(null);
    setBusy(true);
    try {
      await startEvalSession({
        diet,
        allergens,
        city,
        budget: budget ? Number(budget) : 600,
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to start evaluation session.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#FAFAFA] dark:bg-[#0F1115]">
      <div className="mx-auto grid min-h-screen max-w-6xl grid-cols-1 items-center gap-8 px-4 py-10 lg:grid-cols-2 lg:px-8">
        {/* Brand showcase */}
        <div className="hidden flex-col justify-between rounded-[2rem] bg-gradient-to-br from-brand-500 via-orange-500 to-amber-500 p-10 text-white shadow-soft lg:flex lg:min-h-[620px]">
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-white/20 backdrop-blur-sm">
              <Sparkles className="h-6 w-6" />
            </div>
            <div>
              <h1 className="text-2xl font-extrabold tracking-tight">Twiggy Genie</h1>
              <p className="text-xs font-medium text-white/85">Safety-First AI Food Delivery</p>
            </div>
          </div>

          <div className="space-y-4">
            <h2 className="text-4xl font-extrabold leading-tight">
              Order smarter with real MCP tools & deterministic guardrails.
            </h2>
            <p className="text-sm text-white/90">
              Your dietary preferences, allergens, and spending limits are strictly enforced by the backend — never trusted solely to an AI prompt.
            </p>
            <div className="grid grid-cols-2 gap-3 pt-4">
              <div className="rounded-2xl bg-white/15 p-4 backdrop-blur-sm">
                <ShieldCheck className="mb-2 h-5 w-5" />
                <p className="text-sm font-bold">Zero Silent Orders</p>
                <p className="text-xs text-white/80">Single-use expiring confirmation tokens + 2-step approval over ₹2,000.</p>
              </div>
              <div className="rounded-2xl bg-white/15 p-4 backdrop-blur-sm">
                <UtensilsCrossed className="mb-2 h-5 w-5" />
                <p className="text-sm font-bold">120 Restaurants</p>
                <p className="text-xs text-white/80">3,000 dishes across 6 Indian cities with live spice & allergen metadata.</p>
              </div>
            </div>
          </div>

          <p className="text-xs text-white/75">
            Powered by FastAPI · PostgreSQL · Official MCP SDK · LangGraph · Gemini
          </p>
        </div>

        {/* Auth form */}
        <div className="mx-auto w-full max-w-md rounded-[2rem] border border-zinc-200 bg-white p-7 shadow-card sm:p-9 dark:border-zinc-800 dark:bg-[#171A21]">
          <div className="mb-6 flex items-center gap-2.5 lg:hidden">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-brand-500 text-white">
              <Sparkles className="h-5 w-5" />
            </div>
            <span className="text-xl font-extrabold text-zinc-900 dark:text-white">
              Twiggy <span className="text-brand-500">Genie</span>
            </span>
          </div>

          <div className="mb-6 flex rounded-2xl bg-zinc-100 p-1 dark:bg-zinc-900">
            <button
              type="button"
              onClick={() => { setMode('login'); setError(null); }}
              className={`flex-1 rounded-xl py-2 text-sm font-bold transition ${
                mode === 'login'
                  ? 'bg-white text-zinc-900 shadow-sm dark:bg-zinc-800 dark:text-white'
                  : 'text-zinc-500 dark:text-zinc-400'
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() => { setMode('signup'); setError(null); }}
              className={`flex-1 rounded-xl py-2 text-sm font-bold transition ${
                mode === 'signup'
                  ? 'bg-white text-zinc-900 shadow-sm dark:bg-zinc-800 dark:text-white'
                  : 'text-zinc-500 dark:text-zinc-400'
              }`}
            >
              Create Account
            </button>
          </div>

          <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            {mode === 'signup' && (
              <div>
                <label className="mb-1 block text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                  Full Name
                </label>
                <input
                  required
                  type="text"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Aarav Sharma"
                  className="w-full rounded-xl border border-zinc-300 bg-white px-3.5 py-2.5 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20 dark:border-zinc-700 dark:bg-zinc-950"
                />
              </div>
            )}

            <div>
              <label className="mb-1 block text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                Email
              </label>
              <input
                required
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className="w-full rounded-xl border border-zinc-300 bg-white px-3.5 py-2.5 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20 dark:border-zinc-700 dark:bg-zinc-950"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                Password
              </label>
              <input
                required
                type="password"
                minLength={mode === 'signup' ? 8 : 1}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={mode === 'signup' ? 'At least 8 characters' : '••••••••'}
                className="w-full rounded-xl border border-zinc-300 bg-white px-3.5 py-2.5 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20 dark:border-zinc-700 dark:bg-zinc-950"
              />
            </div>

            <div className="rounded-2xl border border-zinc-200 bg-zinc-50/70 p-3.5 dark:border-zinc-800 dark:bg-zinc-900/50">
              <p className="mb-2 text-[11px] font-bold uppercase tracking-wider text-zinc-500">
                {mode === 'signup' ? 'Dietary & Safety Profile' : 'Quick Session Profile (optional)'}
              </p>
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  className="rounded-xl border border-zinc-300 bg-white px-2.5 py-2 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
                  aria-label="City"
                >
                  {CITIES.map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
                <select
                  value={diet}
                  onChange={(e) => setDiet(e.target.value as DietType)}
                  className="rounded-xl border border-zinc-300 bg-white px-2.5 py-2 text-xs font-medium dark:border-zinc-700 dark:bg-zinc-950"
                  aria-label="Diet"
                >
                  {DIETS.map((d) => (
                    <option key={d.value} value={d.value}>{d.label}</option>
                  ))}
                </select>
              </div>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {ALLERGENS.map((a) => {
                  const active = allergens.includes(a);
                  return (
                    <button
                      key={a}
                      type="button"
                      onClick={() => toggleAllergen(a)}
                      className={`rounded-full px-2.5 py-1 text-[11px] font-semibold transition ${
                        active
                          ? 'bg-rose-600 text-white'
                          : 'bg-white text-zinc-600 ring-1 ring-zinc-200 hover:ring-brand-300 dark:bg-zinc-950 dark:text-zinc-300 dark:ring-zinc-700'
                      }`}
                    >
                      No {a.replace('_', ' ')}
                    </button>
                  );
                })}
              </div>
              <input
                type="number"
                min={1}
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                placeholder="Default budget (₹)"
                className="mt-2 w-full rounded-xl border border-zinc-300 bg-white px-3 py-1.5 text-xs dark:border-zinc-700 dark:bg-zinc-950"
              />
            </div>

            {error && (
              <div className="rounded-xl bg-rose-50 p-3 text-xs font-semibold text-rose-700 dark:bg-rose-950/50 dark:text-rose-300">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-2xl bg-gradient-to-r from-brand-500 to-amber-500 py-3 text-sm font-extrabold text-white shadow-soft transition hover:brightness-105 disabled:opacity-60"
            >
              {busy ? 'Please wait...' : mode === 'login' ? 'Sign In' : 'Create Account'}
            </button>
          </form>

          <div className="mt-5 border-t border-zinc-200 pt-5 text-center dark:border-zinc-800">
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleQuickEval()}
              className="inline-flex w-full items-center justify-center gap-2 rounded-2xl border border-brand-300 bg-orange-50 px-4 py-2.5 text-xs font-bold text-brand-700 transition hover:bg-orange-100 disabled:opacity-60 dark:border-brand-800 dark:bg-brand-950/40 dark:text-brand-300 dark:hover:bg-brand-950/70"
            >
              <Sparkles className="h-4 w-4" />
              Launch Isolated Eval Session (POST /api/eval/token)
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
