import React from 'react';
import { Check, ChefHat, PackageCheck, Truck, XCircle } from 'lucide-react';
import { formatISTTime, type OrderStatusEvent } from '../types/api';

const STEPS = [
  { key: 'placed', label: 'Placed', icon: Check },
  { key: 'accepted', label: 'Accepted', icon: Check },
  { key: 'preparing', label: 'Preparing', icon: ChefHat },
  { key: 'out_for_delivery', label: 'Out for Delivery', icon: Truck },
  { key: 'delivered', label: 'Delivered', icon: PackageCheck },
];

export const OrderTimeline: React.FC<{
  status: string;
  history: OrderStatusEvent[];
}> = ({ status, history }) => {
  if (status === 'cancelled') {
    return (
      <div className="flex items-center gap-3 rounded-2xl border border-rose-200 bg-rose-50 p-4 text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">
        <XCircle className="h-6 w-6 shrink-0" />
        <div>
          <p className="text-sm font-bold">Order Cancelled</p>
          <p className="text-xs opacity-85">
            {history.find((h) => h.to_status === 'cancelled')?.note ?? 'This order has been cancelled.'}
          </p>
        </div>
      </div>
    );
  }

  const activeIdx = Math.max(0, STEPS.findIndex((s) => s.key === status));

  return (
    <div className="space-y-2.5" aria-label={`Order status timeline: ${status.replace('_', ' ')}`}>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        {STEPS.map((step, idx) => {
          const Icon = step.icon;
          const done = idx <= activeIdx;
          const current = idx === activeIdx && status !== 'delivered';
          const event = history.find((h) => h.to_status === step.key);

          return (
            <div
              key={step.key}
              aria-current={current ? 'step' : undefined}
              className={`flex flex-col items-center rounded-2xl border p-3 text-center transition-all duration-300 ${
                done
                  ? current
                    ? 'border-brand-500 bg-orange-50 shadow-soft dark:border-brand-500 dark:bg-brand-950/40'
                    : 'border-emerald-200 bg-emerald-50/70 dark:border-emerald-900 dark:bg-emerald-950/30'
                  : 'border-zinc-200 bg-zinc-50 opacity-60 dark:border-zinc-800 dark:bg-zinc-900/40'
              }`}
            >
              <div
                className={`mb-2 rounded-full p-2 transition-colors duration-300 ${
                  done
                    ? current
                      ? 'bg-brand-500 text-white motion-safe:animate-pulse'
                      : 'bg-emerald-500 text-white'
                    : 'bg-zinc-200 text-zinc-500 dark:bg-zinc-800'
                }`}
              >
                <Icon className="h-4 w-4" />
              </div>
              <p className="text-xs font-bold text-zinc-900 dark:text-zinc-100">{step.label}</p>
              {event && (
                <p className="mt-0.5 text-[10px] font-medium text-zinc-500 dark:text-zinc-400">
                  {formatISTTime(event.created_at)}
                </p>
              )}
            </div>
          );
        })}
      </div>
      <p className="text-[11px] text-zinc-500 dark:text-zinc-400">
        Simulated delivery lifecycle (not live courier GPS tracking).
      </p>
    </div>
  );
};
