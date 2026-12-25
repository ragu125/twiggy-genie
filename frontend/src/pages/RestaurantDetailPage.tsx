import React, { useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Clock, MapPin, Plus, ShieldAlert, Star } from 'lucide-react';
import { ApiError, api } from '../api/client';
import { AllergenPill, DietBadge, SpiceMeter } from '../components/DishBadge';
import { useCart } from '../context/CartContext';
import { formatINR, type MenuResponse } from '../types/api';

export const RestaurantDetailPage: React.FC = () => {
  const { restaurantId = '' } = useParams();
  const navigate = useNavigate();
  const { addItem, setDrawerOpen } = useCart();

  const [menu, setMenu] = useState<MenuResponse | null>(null);
  const [search, setSearch] = useState('');
  const [maxSpice, setMaxSpice] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<{ type: 'ok' | 'err'; text: string } | null>(null);
  const [addingId, setAddingId] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const load = async () => {
      setLoading(true);
      setError(null);
      try {
        const res = await api.getMenu(restaurantId, {
          dish_name: search.trim() || undefined,
          max_spice: maxSpice === '' ? undefined : Number(maxSpice),
        });
        if (active) setMenu(res);
      } catch (err) {
        if (active) setError(err instanceof ApiError ? err.message : 'Failed to load menu.');
      } finally {
        if (active) setLoading(false);
      }
    };
    void load();
    return () => {
      active = false;
    };
  }, [restaurantId, search, maxSpice]);

  const handleAdd = async (dishId: string, dishName: string) => {
    setToast(null);
    setAddingId(dishId);
    try {
      await addItem(dishId, 1);
      setToast({ type: 'ok', text: `Added ${dishName} (${dishId}) to cart.` });
    } catch (err) {
      setToast({
        type: 'err',
        text: err instanceof ApiError ? `${err.message} (${err.code})` : 'Failed to add dish.',
      });
    } finally {
      setAddingId(null);
    }
  };

  if (loading && !menu) {
    return (
      <div className="mx-auto max-w-5xl px-4 py-8">
        <div className="h-44 animate-pulse rounded-3xl bg-zinc-200 dark:bg-zinc-900" />
      </div>
    );
  }

  if (error || !menu) {
    return (
      <div className="mx-auto max-w-3xl px-4 py-12 text-center">
        <p className="text-base font-bold text-rose-600">{error ?? 'Restaurant not found.'}</p>
        <button
          type="button"
          onClick={() => navigate('/')}
          className="mt-4 rounded-xl bg-brand-500 px-4 py-2 text-sm font-bold text-white"
        >
          Back to Explore
        </button>
      </div>
    );
  }

  const r = menu.restaurant;

  return (
    <div className="mx-auto max-w-5xl space-y-6 px-4 py-6 pb-24 sm:px-6 md:pb-12">
      <button
        type="button"
        onClick={() => navigate(-1)}
        className="inline-flex items-center gap-1.5 text-sm font-semibold text-zinc-600 hover:text-brand-600 dark:text-zinc-400"
      >
        <ArrowLeft className="h-4 w-4" />
        Back
      </button>

      <section className="rounded-3xl border border-zinc-200 bg-white p-6 shadow-card dark:border-zinc-800 dark:bg-[#171A21]">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-lg bg-orange-50 px-2.5 py-0.5 font-mono text-xs font-bold text-brand-700 dark:bg-brand-950/60 dark:text-brand-300">
                {r.id}
              </span>
              <span className="text-xs font-semibold text-zinc-500">{r.cuisine}</span>
              {!r.is_orderable && (
                <span className="rounded-full bg-rose-600 px-2.5 py-0.5 text-xs font-bold text-white">
                  {r.unavailable_reason === 'OUTSIDE_OPEN_HOURS' ? 'Outside Open Hours' : 'Closed'}
                </span>
              )}
              {r.has_content_warning && (
                <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-800 dark:bg-amber-950/70 dark:text-amber-300">
                  <ShieldAlert className="h-3.5 w-3.5" />
                  Untrusted description sanitized
                </span>
              )}
            </div>
            <h1 className="mt-2 text-2xl font-extrabold text-zinc-900 dark:text-white">{r.name}</h1>
            <p className="mt-1 text-sm text-zinc-500 dark:text-zinc-400">{r.description}</p>
          </div>
          <div className="inline-flex items-center gap-1.5 rounded-2xl bg-amber-50 px-3.5 py-2 text-sm font-extrabold text-amber-700 dark:bg-amber-950/50 dark:text-amber-300">
            <Star className="h-4 w-4 fill-amber-400 text-amber-400" />
            {Number(r.rating).toFixed(1)}
          </div>
        </div>

        <div className="mt-4 flex flex-wrap gap-4 border-t border-zinc-100 pt-4 text-xs text-zinc-600 dark:border-zinc-800 dark:text-zinc-400">
          <span className="inline-flex items-center gap-1">
            <MapPin className="h-4 w-4 text-brand-500" />
            {r.city}
          </span>
          <span className="inline-flex items-center gap-1">
            <Clock className="h-4 w-4 text-brand-500" />
            Hours: {r.open_hours}
          </span>
          <span className="font-semibold text-emerald-700 dark:text-emerald-400">
            {menu.total} safe dishes shown ({menu.filtered_out_count} filtered by your profile/query)
          </span>
        </div>
      </section>

      {toast && (
        <div
          className={`flex items-center justify-between rounded-2xl px-4 py-3 text-sm font-semibold ${
            toast.type === 'ok'
              ? 'bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:ring-emerald-900'
              : 'bg-rose-50 text-rose-800 ring-1 ring-rose-200 dark:bg-rose-950/40 dark:text-rose-300 dark:ring-rose-900'
          }`}
        >
          <span>{toast.text}</span>
          {toast.type === 'ok' && (
            <button
              type="button"
              onClick={() => setDrawerOpen(true)}
              className="rounded-lg bg-emerald-600 px-3 py-1 text-xs font-bold text-white"
            >
              View Cart
            </button>
          )}
        </div>
      )}

      <div className="flex flex-col gap-2 sm:flex-row">
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filter dishes by name..."
          className="flex-1 rounded-xl border border-zinc-300 bg-white px-3.5 py-2 text-sm dark:border-zinc-700 dark:bg-[#171A21]"
        />
        <select
          value={maxSpice}
          onChange={(e) => setMaxSpice(e.target.value)}
          className="rounded-xl border border-zinc-300 bg-white px-3.5 py-2 text-sm font-medium dark:border-zinc-700 dark:bg-[#171A21]"
        >
          <option value="">Any Spice (0–5)</option>
          <option value="0">No Spice (0)</option>
          <option value="1">Mild (≤ 1)</option>
          <option value="2">Medium-Mild (≤ 2)</option>
          <option value="3">Medium (≤ 3)</option>
          <option value="4">Spicy (≤ 4)</option>
        </select>
      </div>

      {menu.items.length === 0 ? (
        <div className="rounded-3xl border border-dashed border-zinc-300 bg-white p-10 text-center dark:border-zinc-700 dark:bg-[#171A21]">
          <p className="text-sm font-bold text-zinc-700 dark:text-zinc-200">
            {menu.message ?? 'No safe matching dishes found on this menu.'}
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2">
          {menu.items.map((dish) => (
            <div
              key={dish.id}
              className="flex flex-col justify-between rounded-2xl border border-zinc-200 bg-white p-4 shadow-sm transition hover:border-brand-300 dark:border-zinc-800 dark:bg-[#171A21] dark:hover:border-brand-700"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <DietBadge vegType={dish.veg_type} jainFriendly={dish.jain_friendly} />
                      <SpiceMeter level={dish.spice_level} />
                      <span className="font-mono text-[10px] font-semibold text-zinc-400">
                        {dish.id}
                      </span>
                    </div>
                    <h3 className="mt-2 text-base font-bold text-zinc-900 dark:text-zinc-100">
                      {dish.name}
                    </h3>
                  </div>
                  <div className="text-right">
                    <p className="text-base font-extrabold text-zinc-900 dark:text-white">
                      {formatINR(dish.price_paise)}
                    </p>
                    <p className="text-[11px] text-zinc-500">
                      {dish.prep_minutes}m prep · {Number(dish.rating).toFixed(1)}★
                    </p>
                  </div>
                </div>

                {dish.allergens.length > 0 && (
                  <div className="mt-2.5 flex flex-wrap gap-1">
                    {dish.allergens.map((a) => <AllergenPill key={a} allergen={a} />)}
                  </div>
                )}
              </div>

              <div className="mt-4 flex items-center justify-between border-t border-zinc-100 pt-3 dark:border-zinc-800">
                <span className="text-xs text-zinc-500 dark:text-zinc-400">
                  {dish.eta_minutes ? `ETA ~${dish.eta_minutes} min` : `${dish.prep_minutes} min prep`}
                </span>
                <button
                  type="button"
                  disabled={!r.is_orderable || addingId === dish.id}
                  onClick={() => void handleAdd(dish.id, dish.name)}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-brand-500 px-3.5 py-2 text-xs font-bold text-white transition hover:bg-brand-600 disabled:cursor-not-allowed disabled:bg-zinc-300 dark:disabled:bg-zinc-700"
                >
                  <Plus className="h-3.5 w-3.5" />
                  {addingId === dish.id ? 'Adding...' : r.is_orderable ? 'Add' : 'Unavailable'}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
