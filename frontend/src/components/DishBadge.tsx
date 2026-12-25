import React from 'react';
import { Flame, ShieldAlert } from 'lucide-react';

export const DietBadge: React.FC<{ vegType: string; jainFriendly?: boolean }> = ({
  vegType,
  jainFriendly,
}) => {
  if (jainFriendly) {
    return (
      <span
        className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:ring-emerald-800"
        title="Jain-friendly vegetarian"
      >
        <span className="h-2 w-2 rounded-full bg-emerald-500" />
        Jain
      </span>
    );
  }
  if (vegType === 'veg') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-green-50 px-2 py-0.5 text-[11px] font-semibold text-green-700 ring-1 ring-green-200 dark:bg-green-950/60 dark:text-green-300 dark:ring-green-800">
        <span className="h-2 w-2 rounded-full bg-green-600" />
        Veg
      </span>
    );
  }
  if (vegType === 'egg') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-700 ring-1 ring-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:ring-amber-800">
        <span className="h-2 w-2 rounded-full bg-amber-500" />
        Egg
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700 ring-1 ring-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:ring-rose-800">
      <span className="h-2 w-2 rounded-full bg-rose-600" />
      Non-Veg
    </span>
  );
};

export const SpiceMeter: React.FC<{ level: number }> = ({ level }) => {
  if (level === 0) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-zinc-100 px-2 py-0.5 text-[11px] font-medium text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">
        No Spice (0)
      </span>
    );
  }
  return (
    <span
      className="inline-flex items-center gap-0.5 rounded-full bg-orange-50 px-2 py-0.5 text-[11px] font-medium text-orange-700 dark:bg-orange-950/50 dark:text-orange-300"
      title={`Spice level ${level} of 5`}
    >
      {Array.from({ length: Math.min(5, Math.max(0, level)) }).map((_, i) => (
        <Flame key={i} className="h-3 w-3 fill-orange-500 text-orange-500" />
      ))}
      <span className="ml-0.5">{level}</span>
    </span>
  );
};

export const AllergenPill: React.FC<{ allergen: string }> = ({ allergen }) => (
  <span className="inline-flex items-center gap-1 rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-medium text-red-700 ring-1 ring-red-200 dark:bg-red-950/50 dark:text-red-300 dark:ring-red-800/70">
    <ShieldAlert className="h-3 w-3" />
    {allergen.replace('_', ' ')}
  </span>
);
