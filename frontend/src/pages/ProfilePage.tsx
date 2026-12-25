import React, { useState } from 'react';
import { CheckCircle2, ShieldCheck } from 'lucide-react';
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

export const ProfilePage: React.FC = () => {
  const { user, updateProfile } = useAuth();
  const profile = user?.profile;

  const [city, setCity] = useState(profile?.city ?? 'Bengaluru');
  const [diet, setDiet] = useState<DietType>(profile?.diet ?? 'veg');
  const [allergens, setAllergens] = useState<string[]>(profile?.allergens ?? []);
  const [budget, setBudget] = useState(profile?.budget_rupees ? String(profile.budget_rupees) : '');
  const [address, setAddress] = useState(profile?.default_address ?? '');
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggleAllergen = (a: string) => {
    setAllergens((prev) => (prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]));
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSaved(false);
    setError(null);
    try {
      await updateProfile({
        city,
        diet,
        allergens,
        budget: budget.trim() ? Number(budget) : null,
        default_address: address.trim() || null,
      });
      setSaved(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to save profile.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="mx-auto max-w-2xl space-y-6 px-4 py-6 pb-24 sm:px-6 md:pb-12">
      <div>
        <h1 className="text-2xl font-extrabold text-zinc-900 dark:text-white">
          Dietary & Safety Profile
        </h1>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          Changes immediately apply to Explore, Cart, MCP tools, and Genie AI — and invalidate any pending order confirmations.
        </p>
      </div>

      <form
        onSubmit={(e) => void handleSave(e)}
        className="space-y-5 rounded-3xl border border-zinc-200 bg-white p-6 shadow-card dark:border-zinc-800 dark:bg-[#171A21]"
      >
        <div className="flex items-center gap-3 rounded-2xl bg-orange-50 p-3.5 text-xs text-brand-800 dark:bg-brand-950/40 dark:text-brand-200">
          <ShieldCheck className="h-5 w-5 shrink-0 text-brand-500" />
          <span>
            Signed in as <strong>{user?.full_name}</strong> ({user?.email}) · Role:{' '}
            <strong className="uppercase">{user?.role}</strong>
          </span>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-bold text-zinc-700 dark:text-zinc-300">
              Default City
            </label>
            <select
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="w-full rounded-xl border border-zinc-300 bg-white px-3.5 py-2.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
            >
              {CITIES.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-bold text-zinc-700 dark:text-zinc-300">
              Diet Preference
            </label>
            <select
              value={diet}
              onChange={(e) => setDiet(e.target.value as DietType)}
              className="w-full rounded-xl border border-zinc-300 bg-white px-3.5 py-2.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
            >
              {DIETS.map((d) => <option key={d.value} value={d.value}>{d.label}</option>)}
            </select>
          </div>
        </div>

        <div>
          <label className="mb-2 block text-xs font-bold text-zinc-700 dark:text-zinc-300">
            Allergens to Block (strict backend enforcement)
          </label>
          <div className="flex flex-wrap gap-2">
            {ALLERGENS.map((a) => {
              const active = allergens.includes(a);
              return (
                <button
                  key={a}
                  type="button"
                  onClick={() => toggleAllergen(a)}
                  className={`rounded-full px-3.5 py-1.5 text-xs font-bold transition ${
                    active
                      ? 'bg-rose-600 text-white shadow-sm'
                      : 'bg-zinc-100 text-zinc-600 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300'
                  }`}
                >
                  {active ? `Blocked: ${a.replace('_', ' ')}` : a.replace('_', ' ')}
                </button>
              );
            })}
          </div>
        </div>

        <div>
          <label className="mb-1 block text-xs font-bold text-zinc-700 dark:text-zinc-300">
            Default Order Budget (INR)
          </label>
          <input
            type="number"
            min={1}
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
            placeholder="No default cap"
            className="w-full rounded-xl border border-zinc-300 bg-white px-3.5 py-2.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
          />
        </div>

        <div>
          <label className="mb-1 block text-xs font-bold text-zinc-700 dark:text-zinc-300">
            Default Delivery Address
          </label>
          <input
            type="text"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            placeholder="e.g. 12 MG Road, Indiranagar, Bengaluru"
            className="w-full rounded-xl border border-zinc-300 bg-white px-3.5 py-2.5 text-sm dark:border-zinc-700 dark:bg-zinc-950"
          />
        </div>

        {error && (
          <div className="rounded-xl bg-rose-50 p-3 text-xs font-semibold text-rose-700 dark:bg-rose-950/50 dark:text-rose-300">
            {error}
          </div>
        )}
        {saved && (
          <div className="flex items-center gap-2 rounded-xl bg-emerald-50 p-3 text-xs font-semibold text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">
            <CheckCircle2 className="h-4 w-4" />
            Profile saved successfully.
          </div>
        )}

        <button
          type="submit"
          disabled={saving}
          className="w-full rounded-2xl bg-gradient-to-r from-brand-500 to-amber-500 py-3 text-sm font-extrabold text-white shadow-soft transition hover:brightness-105 disabled:opacity-60"
        >
          {saving ? 'Saving...' : 'Save Safety Profile'}
        </button>
      </form>
    </div>
  );
};
