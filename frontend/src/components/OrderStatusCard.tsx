import React from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Clock, PackageCheck, Radio, XCircle } from 'lucide-react';
import { formatISTTime, type OrderStatusCardData } from '../types/api';

const STATUS_STYLE: Record<string, string> = {
  placed: 'bg-orange-100 text-brand-700 dark:bg-brand-950/60 dark:text-brand-300',
  accepted: 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300',
  preparing: 'bg-blue-100 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300',
  out_for_delivery: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300',
  delivered: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300',
  cancelled: 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300',
};

export const OrderStatusCard: React.FC<{ data: OrderStatusCardData }> = ({ data }) => {
  const isTerminal = data.status === 'delivered' || data.status === 'cancelled';
  const badgeClass =
    STATUS_STYLE[data.status] ??
    'bg-zinc-100 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-200';

  return (
    <div className="mt-2 rounded-2xl border border-zinc-200 bg-white p-3.5 shadow-sm dark:border-zinc-700 dark:bg-[#171A21]">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          {data.status === 'cancelled' ? (
            <XCircle className="h-4 w-4 text-rose-500" />
          ) : data.status === 'delivered' ? (
            <PackageCheck className="h-4 w-4 text-emerald-500" />
          ) : (
            <Radio className="h-4 w-4 text-brand-500 motion-safe:animate-pulse" />
          )}
          <span className="font-mono text-xs font-bold text-brand-600 dark:text-brand-400">
            {data.order_number ?? data.id}
          </span>
        </div>
        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${badgeClass}`}>
          {data.status.replace(/_/g, ' ')}
        </span>
      </div>

      {data.restaurant_name && (
        <p className="mt-1 text-xs font-bold text-zinc-900 dark:text-zinc-100">
          {data.restaurant_name}
        </p>
      )}

      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-500 dark:text-zinc-400">
        <span className="inline-flex items-center gap-1">
          <Clock className="h-3 w-3 text-brand-500" />
          {isTerminal
            ? data.status === 'delivered'
              ? 'Completed (simulated)'
              : 'Cancelled'
            : `ETA ~${data.remaining_eta_minutes ?? data.eta_minutes ?? '—'} min (simulated)`}
          {data.updated_at ? ` · ${formatISTTime(data.updated_at)}` : ''}
        </span>
        <Link
          to={`/orders?placed=${encodeURIComponent(data.id)}`}
          className="inline-flex items-center gap-1 font-bold text-brand-600 hover:underline dark:text-brand-400"
        >
          Track Live
          <ArrowRight className="h-3 w-3" />
        </Link>
      </div>
    </div>
  );
};
