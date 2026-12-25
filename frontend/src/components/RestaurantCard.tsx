import React from 'react';
import { Clock, MapPin, ShieldAlert, Star, Utensils } from 'lucide-react';
import type { RestaurantSummary } from '../types/api';

interface RestaurantCardProps {
  restaurant: RestaurantSummary;
  onSelect: (id: string) => void;
}

const CUISINE_GRADIENTS: Record<string, string> = {
  'South Indian': 'from-orange-500 via-amber-500 to-yellow-400',
  'North Indian': 'from-orange-600 via-orange-500 to-amber-400',
  Biryani: 'from-amber-600 via-orange-500 to-red-500',
  Chinese: 'from-red-500 via-orange-500 to-amber-500',
  'Street Food': 'from-orange-500 via-rose-500 to-pink-500',
  Healthy: 'from-emerald-500 via-teal-500 to-cyan-500',
  Desserts: 'from-pink-500 via-rose-500 to-orange-400',
  Seafood: 'from-sky-500 via-cyan-500 to-teal-500',
};

export const RestaurantCard: React.FC<RestaurantCardProps> = ({ restaurant, onSelect }) => {
  const grad = CUISINE_GRADIENTS[restaurant.cuisine] ?? 'from-orange-500 to-amber-500';
  const closed = !restaurant.is_orderable;

  return (
    <button
      type="button"
      onClick={() => onSelect(restaurant.id)}
      className="group flex h-full w-full flex-col overflow-hidden rounded-2xl border border-zinc-200 bg-white text-left shadow-card transition-all duration-200 hover:-translate-y-0.5 hover:border-brand-300 hover:shadow-soft dark:border-zinc-800 dark:bg-[#171A21] dark:hover:border-brand-600"
    >
      <div className={`relative h-28 w-full bg-gradient-to-br ${grad} p-4 ${closed ? 'opacity-65 grayscale-[40%]' : ''}`}>
        <div className="flex items-start justify-between gap-2">
          <span className="inline-flex items-center gap-1 rounded-full bg-black/30 px-2.5 py-1 text-[11px] font-semibold text-white backdrop-blur-sm">
            <Utensils className="h-3 w-3" />
            {restaurant.cuisine}
          </span>
          <span className="inline-flex items-center gap-1 rounded-full bg-white/95 px-2 py-0.5 text-xs font-bold text-zinc-900 shadow-sm">
            <Star className="h-3.5 w-3.5 fill-amber-400 text-amber-400" />
            {Number(restaurant.rating).toFixed(1)}
          </span>
        </div>

        <div className="absolute bottom-3 left-4 right-4 flex items-center justify-between gap-2">
          <span className="rounded-md bg-white/20 px-2 py-0.5 text-[11px] font-semibold text-white backdrop-blur-sm">
            {restaurant.id} · {'₹'.repeat(Math.max(1, Math.min(4, restaurant.price_band)))}
          </span>
          {closed && (
            <span className="rounded-full bg-rose-600 px-2.5 py-0.5 text-[11px] font-bold text-white shadow">
              {restaurant.unavailable_reason === 'OUTSIDE_OPEN_HOURS' ? 'Outside Hours' : 'Closed'}
            </span>
          )}
        </div>
      </div>

      <div className="flex flex-1 flex-col p-4">
        <div className="flex items-start justify-between gap-2">
          <h3 className="text-base font-bold text-zinc-900 group-hover:text-brand-600 dark:text-zinc-100 dark:group-hover:text-brand-400">
            {restaurant.name}
          </h3>
          {restaurant.has_content_warning && (
            <span
              className="inline-flex shrink-0 items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-800 dark:bg-amber-950/70 dark:text-amber-300"
              title="Suspicious text was sanitized from this listing's description"
            >
              <ShieldAlert className="h-3 w-3" />
              Sanitized
            </span>
          )}
        </div>

        <p className="mt-1 line-clamp-2 text-xs text-zinc-500 dark:text-zinc-400">
          {restaurant.description}
        </p>

        <div className="mt-auto flex flex-wrap items-center justify-between gap-2 pt-4 text-xs text-zinc-600 dark:text-zinc-400">
          <span className="inline-flex items-center gap-1">
            <MapPin className="h-3.5 w-3.5 text-brand-500" />
            {restaurant.city}
          </span>
          <span className="inline-flex items-center gap-1">
            <Clock className="h-3.5 w-3.5 text-brand-500" />
            {restaurant.open_hours}
            {restaurant.estimated_travel_minutes ? ` · ~${restaurant.estimated_travel_minutes}m travel` : ''}
          </span>
        </div>

        {restaurant.safe_dish_count !== null && (
          <div className="mt-3 border-t border-zinc-100 pt-2.5 text-xs font-medium text-emerald-700 dark:border-zinc-800 dark:text-emerald-400">
            {restaurant.safe_dish_count} safe matching {restaurant.safe_dish_count === 1 ? 'dish' : 'dishes'}
          </div>
        )}
      </div>
    </button>
  );
};
