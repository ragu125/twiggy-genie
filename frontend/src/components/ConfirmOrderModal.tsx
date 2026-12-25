import React, { useEffect } from 'react';
import { AlertTriangle, CheckCircle2, Clock, MapPin, ShieldCheck, X } from 'lucide-react';
import { formatINR, formatISTTime, type PendingConfirmation } from '../types/api';

interface ConfirmOrderModalProps {
  pending: PendingConfirmation | null;
  submitting: boolean;
  error: string | null;
  onApprove: () => void;
  onDecline: () => void;
}

export const ConfirmOrderModal: React.FC<ConfirmOrderModalProps> = ({
  pending,
  submitting,
  error,
  onApprove,
  onDecline,
}) => {
  useEffect(() => {
    if (!pending) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !submitting) onDecline();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [pending, submitting, onDecline]);

  if (!pending) return null;

  const isHVStep = pending.stage === 'high_value';
  const isHVOrder = pending.requires_high_value_confirm || pending.total_paise > 200000;
  const pricing = pending.summary?.pricing;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-labelledby="confirm-order-title"
    >
      <div className="w-full max-w-lg overflow-hidden rounded-3xl border border-zinc-200 bg-white shadow-2xl dark:border-zinc-800 dark:bg-[#171A21]">
        <div
          className={`flex items-start justify-between gap-3 p-5 text-white ${
            isHVStep
              ? 'bg-gradient-to-r from-rose-600 to-orange-600'
              : 'bg-gradient-to-r from-brand-500 to-amber-500'
          }`}
        >
          <div className="flex items-center gap-3">
            <div className="rounded-2xl bg-white/20 p-2.5">
              {isHVStep ? <AlertTriangle className="h-6 w-6" /> : <ShieldCheck className="h-6 w-6" />}
            </div>
            <div>
              <h2 id="confirm-order-title" className="text-base font-extrabold leading-snug sm:text-lg">
                {isHVStep ? 'High-Value Order Verification (Step\u00a02\u00a0of\u00a02)' : 'Confirm Your Order'}
              </h2>
              <p className="text-xs text-white/90">
                {isHVStep
                  ? 'This total exceeds ₹2,000. Explicit second approval is required.'
                  : 'Please review the exact total and details before authorizing placement.'}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onDecline}
            disabled={submitting}
            className="rounded-xl p-1.5 hover:bg-white/20"
            aria-label="Cancel confirmation"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="space-y-4 p-5">
          {pending.summary?.restaurant_name && (
            <div className="flex items-center justify-between text-sm">
              <span className="font-bold text-zinc-900 dark:text-zinc-100">
                {pending.summary.restaurant_name}
              </span>
              <span className="rounded-full bg-zinc-100 px-2.5 py-0.5 font-mono text-[11px] text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">
                Cart v{pending.cart_version}
              </span>
            </div>
          )}

          {pending.summary?.items && pending.summary.items.length > 0 && (
            <div className="max-h-40 space-y-2 overflow-y-auto rounded-2xl border border-zinc-200 bg-zinc-50 p-3 dark:border-zinc-800 dark:bg-zinc-900/60">
              {pending.summary.items.map((it) => (
                <div key={it.dish_id} className="flex items-center justify-between text-sm">
                  <span className="text-zinc-700 dark:text-zinc-200">
                    <span className="font-bold text-brand-600 dark:text-brand-400">{it.quantity}×</span>{' '}
                    {it.name}
                    <span className="ml-1.5 font-mono text-[10px] text-zinc-400">{it.dish_id}</span>
                  </span>
                  <span className="font-semibold text-zinc-900 dark:text-zinc-100">
                    {formatINR(it.line_total_paise)}
                  </span>
                </div>
              ))}
            </div>
          )}

          <div className="space-y-1.5 rounded-2xl border border-zinc-200 p-3.5 text-sm dark:border-zinc-800">
            {pricing && (
              <>
                <div className="flex justify-between text-zinc-500 dark:text-zinc-400">
                  <span>Subtotal</span>
                  <span>{formatINR(pricing.subtotal_paise)}</span>
                </div>
                <div className="flex justify-between text-zinc-500 dark:text-zinc-400">
                  <span>Taxes (5%)</span>
                  <span>{formatINR(pricing.tax_paise)}</span>
                </div>
                <div className="flex justify-between text-zinc-500 dark:text-zinc-400">
                  <span>Delivery Fee</span>
                  <span>{pricing.delivery_fee_paise === 0 ? 'FREE' : formatINR(pricing.delivery_fee_paise)}</span>
                </div>
              </>
            )}
            <div className="flex items-center justify-between border-t border-zinc-200 pt-2 text-base font-extrabold text-zinc-900 dark:border-zinc-800 dark:text-zinc-100">
              <span>Final Payable Total</span>
              <span className="text-brand-600 dark:text-brand-400">{formatINR(pending.total_paise)}</span>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-2 text-xs text-zinc-600 sm:grid-cols-2 dark:text-zinc-400">
            {pending.summary?.delivery_address && (
              <div className="flex items-center gap-2 rounded-xl bg-zinc-50 p-2.5 dark:bg-zinc-900/60">
                <MapPin className="h-4 w-4 shrink-0 text-brand-500" />
                <span className="truncate">{pending.summary.delivery_address}</span>
              </div>
            )}
            {pending.summary?.eta_minutes && (
              <div className="flex items-center gap-2 rounded-xl bg-zinc-50 p-2.5 dark:bg-zinc-900/60">
                <Clock className="h-4 w-4 shrink-0 text-brand-500" />
                <span>Estimated arrival: {pending.summary.eta_minutes} min</span>
              </div>
            )}
          </div>
          {pending.expires_at && (
            <p className="text-[11px] text-zinc-500 dark:text-zinc-400">
              Confirmation window expires at <strong>{formatISTTime(pending.expires_at)}</strong>.
            </p>
          )}

          {isHVOrder && !isHVStep && (
            <div className="flex items-start gap-2 rounded-xl bg-amber-50 p-3 text-xs font-medium text-amber-800 ring-1 ring-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:ring-amber-800">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                Because this order exceeds ₹2,000, clicking below records Step 1 only. You will be asked for a second explicit approval before placement.
              </span>
            </div>
          )}

          {error && (
            <div className="rounded-xl bg-rose-50 p-3 text-xs font-semibold text-rose-700 ring-1 ring-rose-200 dark:bg-rose-950/50 dark:text-rose-300 dark:ring-rose-800">
              {error}
            </div>
          )}

          <div className="flex flex-col-reverse gap-2.5 pt-1 sm:flex-row sm:justify-end">
            <button
              type="button"
              onClick={onDecline}
              disabled={submitting}
              className="rounded-xl border border-zinc-300 px-4 py-2.5 text-sm font-semibold text-zinc-700 hover:bg-zinc-50 disabled:opacity-50 dark:border-zinc-700 dark:text-zinc-200 dark:hover:bg-zinc-800"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={onApprove}
              disabled={submitting}
              className={`inline-flex items-center justify-center gap-2 rounded-xl px-5 py-2.5 text-sm font-bold text-white shadow-sm transition hover:brightness-105 disabled:opacity-60 ${
                isHVStep ? 'bg-rose-600' : 'bg-brand-500'
              }`}
            >
              <CheckCircle2 className="h-4 w-4" />
              {submitting
                ? 'Processing...'
                : isHVStep
                  ? `Confirm High-Value Order (${formatINR(pending.total_paise)})`
                  : isHVOrder
                    ? 'Approve Step 1 of 2'
                    : `Confirm & Place Order (${formatINR(pending.total_paise)})`}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
