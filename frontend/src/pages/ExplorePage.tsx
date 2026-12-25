import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { CloudSun, Clock, Search, Sparkles, SlidersHorizontal } from 'lucide-react';
import { ApiError, api } from '../api/client';
import { RestaurantCard } from '../components/RestaurantCard';
import { useAuth } from '../context/AuthContext';
import type { RestaurantSummary } from '../types/api';

const CITIES = ['All Cities', 'Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune'];
const CUISINES = [
  'All Cuisines',
  'South Indian',
  'North Indian',
  'Biryani',
  'Chinese',
  'Street Food',
  'Healthy',
  'Desserts',
  'Seafood',
];

export const ExplorePage: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();

  const [city, setCity] = useState(user?.profile?.city ?? 'Bengaluru');
  const [cuisine, setCuisine] = useState('All Cuisines');
  const [query, setQuery] = useState('');
  const [openOnly, setOpenOnly] = useState(false);
  const [sortBy, setSortBy] = useState<'rating_desc' | 'name_asc' | 'price_asc' | 'eta_asc'>('rating_desc');
  const [restaurants, setRestaurants] = useState<RestaurantSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [message, setMessage] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [contextData, setContextData] = useState<{
    meal: { label: string };
    weather: { available: boolean; source: string; temperature_c?: number | null; condition?: string; reason?: string };
    chips: { id: string; label: string; prompt: string; source: string }[];
  } | null>(null);

  useEffect(() => {
    let active = true;
    const loadCtx = async () => {
      try {
        const ctx = await api.getContextRecommendations(city === 'All Cities' ? undefined : city);
        if (active) setContextData(ctx);
      } catch {
        if (active) setContextData(null);
      }
    };
    void loadCtx();
    return () => {
      active = false;
    };
  }, [city]);

  useEffect(() => {
    let active = true;
    const load = async () => {
      setLoading(true);
      setError(null);
      try {
        const res = await api.listRestaurants({
          city: city === 'All Cities' ? undefined : city,
          cuisine: cuisine === 'All Cuisines' ? undefined : cuisine,
          name: query.trim() || undefined,
          open_only: openOnly,
          sort_by: sortBy,
          limit: 60,
        });
        if (!active) return;
        setRestaurants(res.items);
        setTotal(res.total);
        setMessage(res.message);
      } catch (err) {
        if (!active) return;
        setError(err instanceof ApiError ? err.message : 'Failed to load restaurants.');
      } finally {
        if (active) setLoading(false);
      }
    };
    void load();
    return () => {
      active = false;
    };
  }, [city, cuisine, query, openOnly, sortBy]);

  return (
    <div className="mx-auto max-w-7xl space-y-6 px-4 py-6 pb-24 sm:px-6 md:pb-10">
      {/* Hero Banner */}
      <section className="overflow-hidden rounded-3xl bg-gradient-to-r from-brand-500 via-orange-500 to-amber-500 p-6 text-white shadow-soft sm:p-8">
        <div className="flex flex-col justify-between gap-5 md:flex-row md:items-center">
          <div className="max-w-xl space-y-2">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-white/20 px-3 py-1 text-xs font-semibold backdrop-blur-sm">
              <Sparkles className="h-3.5 w-3.5" />
              Safety-Verified for {user?.profile?.diet ?? 'your diet'}
              {user?.profile?.allergens?.length ? ` · No ${user.profile.allergens.join(', ')}` : ''}
            </span>
            <h1 className="text-2xl font-extrabold tracking-tight sm:text-3xl">
              Craving something great in {city === 'All Cities' ? 'India' : city}?
            </h1>
            <p className="text-sm text-white/90">
              Every listing below is filtered live against your profile diet, allergens, and open-hours rules.
            </p>
          </div>
          <button
            type="button"
            onClick={() => navigate('/genie')}
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-2xl bg-white px-5 py-3 text-sm font-extrabold text-brand-600 shadow-lg transition hover:scale-[1.02]"
          >
            <Sparkles className="h-4 w-4" />
            Ask Genie AI
          </button>
        </div>
      </section>

      {/* Time & City Weather Context Chips */}
      {contextData && (
        <section className="flex flex-wrap items-center gap-2 rounded-2xl border border-zinc-200 bg-white px-4 py-3 text-xs shadow-sm dark:border-zinc-800 dark:bg-[#171A21]">
          <span className="inline-flex items-center gap-1.5 font-bold text-zinc-700 dark:text-zinc-200">
            <Clock className="h-3.5 w-3.5 text-brand-500" />
            {contextData.meal.label} (IST)
          </span>
          <span className="inline-flex items-center gap-1 rounded-full bg-zinc-100 px-2.5 py-0.5 text-[11px] text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">
            <CloudSun className="h-3.5 w-3.5 text-amber-500" />
            {contextData.weather.available
              ? `${Math.round(contextData.weather.temperature_c ?? 0)}°C · ${contextData.weather.condition ?? 'clear'} (${contextData.weather.source})`
              : 'Weather unavailable (time-only)'}
          </span>
          <div className="flex flex-wrap gap-1.5">
            {contextData.chips.map((chip) => (
              <button
                key={chip.id}
                type="button"
                onClick={() => navigate('/genie')}
                className="rounded-full border border-brand-200 bg-orange-50 px-3 py-1 text-[11px] font-bold text-brand-700 transition hover:bg-orange-100 dark:border-brand-800 dark:bg-brand-950/40 dark:text-brand-300"
              >
                {chip.label}
              </button>
            ))}
          </div>
        </section>
      )}

      {/* Filters */}
      <section className="flex flex-col gap-3 rounded-2xl border border-zinc-200 bg-white p-4 shadow-sm lg:flex-row lg:items-center dark:border-zinc-800 dark:bg-[#171A21]">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-400" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search restaurants by name..."
            className="w-full rounded-xl border border-zinc-300 bg-zinc-50 py-2 pl-9 pr-3 text-sm focus:border-brand-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-brand-500/20 dark:border-zinc-700 dark:bg-zinc-950"
          />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={city}
            onChange={(e) => setCity(e.target.value)}
            className="rounded-xl border border-zinc-300 bg-white px-3 py-2 text-sm font-medium dark:border-zinc-700 dark:bg-zinc-950"
            aria-label="Filter by city"
          >
            {CITIES.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
          <select
            value={cuisine}
            onChange={(e) => setCuisine(e.target.value)}
            className="rounded-xl border border-zinc-300 bg-white px-3 py-2 text-sm font-medium dark:border-zinc-700 dark:bg-zinc-950"
            aria-label="Filter by cuisine"
          >
            {CUISINES.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
          <select
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as typeof sortBy)}
            className="rounded-xl border border-zinc-300 bg-white px-3 py-2 text-sm font-medium dark:border-zinc-700 dark:bg-zinc-950"
            aria-label="Sort restaurants"
          >
            <option value="rating_desc">Top Rated</option>
            <option value="price_asc">Price Band: Low–High</option>
            <option value="eta_asc">Fastest Delivery</option>
            <option value="name_asc">Name: A–Z</option>
          </select>
          <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-zinc-300 px-3 py-2 text-xs font-semibold dark:border-zinc-700">
            <input
              type="checkbox"
              checked={openOnly}
              onChange={(e) => setOpenOnly(e.target.checked)}
              className="accent-brand-500"
            />
            Orderable Now
          </label>
        </div>
      </section>

      <div className="flex items-center justify-between text-xs font-semibold text-zinc-500 dark:text-zinc-400">
        <span className="inline-flex items-center gap-1.5">
          <SlidersHorizontal className="h-3.5 w-3.5 text-brand-500" />
          {loading ? 'Loading restaurants...' : `${total} restaurants found`}
        </span>
      </div>

      {error && (
        <div className="rounded-2xl border border-rose-200 bg-rose-50 p-4 text-sm font-semibold text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">
          {error}
        </div>
      )}

      {loading ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => (
            <div
              key={i}
              className="h-64 animate-pulse rounded-2xl border border-zinc-200 bg-zinc-100 dark:border-zinc-800 dark:bg-zinc-900"
            />
          ))}
        </div>
      ) : restaurants.length === 0 ? (
        <div className="rounded-3xl border border-dashed border-zinc-300 bg-white p-10 text-center dark:border-zinc-700 dark:bg-[#171A21]">
          <p className="text-base font-bold text-zinc-800 dark:text-zinc-200">
            {message ?? 'No safe matching restaurants found.'}
          </p>
          <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
            Try changing city, cuisine, or turning off "Orderable Now" to view scheduled menus. Your safety rules stay enforced.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {restaurants.map((r) => (
            <RestaurantCard
              key={r.id}
              restaurant={r}
              onSelect={(id) => navigate(`/restaurants/${id}`)}
            />
          ))}
        </div>
      )}
    </div>
  );
};
