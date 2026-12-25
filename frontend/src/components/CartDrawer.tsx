import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Clock, MapPin, Minus, Plus, ShoppingBag, Trash2, X } from 'lucide-react';
import { ApiError, api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { useCart } from '../context/CartContext';
import { formatINR, type PendingConfirmation } from '../types/api';
import { ConfirmOrderModal } from './ConfirmOrderModal';

export const CartDrawer: React.FC = () => {
  const { user } = useAuth();
  const { cart, drawerOpen, setDrawerOpen, updateItem, removeItem, clearCart, refreshCart } = useCart();
  const navigate = useNavigate();

  const [address, setAddress] = useState(user?.profile?.default_address ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<PendingConfirmation | null>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);

  useEffect(() => {
    if (user?.profile?.default_address !== undefined) {
      setAddress(user.profile.default_address ?? '');
    }
  }, [user?.profile?.default_address]);

  useEffect(() => {
    if (!drawerOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setDrawerOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [drawerOpen, setDrawerOpen]);

  if (!drawerOpen) return null;

  const handleQty = async (dishId: string, nextQty: number) => {
    setError(null);
    setBusy(true);
    try {
      await updateItem(dishId, nextQty);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to update quantity.');
    } finally {
      setBusy(false);
    }
  };

  const handlePreview = async () => {
    setError(null);
    setConfirmError(null);
    setBusy(true);
    try {
      const addr = address.trim() || user?.profile?.default_address || `${user?.profile?.city ?? 'Bengaluru'}`;
      const prev = await api.previewOrder({ delivery_address: addr });
      setPending({
        source: 'cart',
        confirmation_id: prev.confirmation_id,
        high_value_challenge: prev.high_value_challenge,
        stage: 'normal',
        cart_version: prev.cart_version,
        total_paise: prev.pricing.total_paise,
        requires_high_value_confirm: prev.requires_high_value_confirm,
        expires_at: prev.expires_at,
        summary: {
          restaurant_name: prev.restaurant_name,
          items: prev.items,
          pricing: prev.pricing,
          delivery_address: prev.delivery_address,
          eta_minutes: prev.eta_minutes,
        },
      });
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message} (${err.code})` : 'Preview failed.');
    } finally {
      setBusy(false);
    }
  };

  const handleApprove = async () => {
    if (!pending) return;
    setConfirmError(null);
    if (pending.stage === 'normal' && pending.requires_high_value_confirm) {
      setPending({ ...pending, stage: 'high_value' });
      return;
    }

    setConfirmBusy(true);
    try {
      if (pending.stage === 'high_value' && pending.high_value_challenge) {
        await api.confirmHighValue(pending.confirmation_id, pending.high_value_challenge);
      }
      const order = await api.placeOrder(pending.confirmation_id);
      setPending(null);
      setDrawerOpen(false);
      await refreshCart();
      navigate(`/orders?placed=${encodeURIComponent(order.id)}`);
    } catch (err) {
      setConfirmError(err instanceof ApiError ? `${err.message} (${err.code})` : 'Order placement failed.');
    } finally {
      setConfirmBusy(false);
    }
  };

  const items = cart?.items ?? [];
  const pricing = cart?.pricing;

  return (
    <>
      <div className="fixed inset-0 z-40 flex justify-end bg-black/45 backdrop-blur-[2px]">
        <div
          className="fixed inset-0"
          onClick={() => setDrawerOpen(false)}
          aria-hidden="true"
        />
        <aside
          role="dialog"
          aria-modal="true"
          aria-label="Shopping cart"
          className="relative z-10 flex h-full w-full max-w-md flex-col border-l border-zinc-200 bg-white shadow-2xl dark:border-zinc-800 dark:bg-[#171A21]"
        >
          <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-4 dark:border-zinc-800">
            <div className="flex items-center gap-2.5">
              <div className="rounded-xl bg-brand-100 p-2 text-brand-600 dark:bg-brand-950/60 dark:text-brand-400">
                <ShoppingBag className="h-5 w-5" />
              </div>
              <div>
                <h2 className="text-base font-extrabold text-zinc-900 dark:text-zinc-100">Your Cart</h2>
                {cart && (
                  <p className="text-[11px] text-zinc-500 dark:text-zinc-400">
                    {cart.restaurant_name ? `${cart.restaurant_name} · ` : ''}v{cart.cart_version}
                  </p>
                )}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setDrawerOpen(false)}
              className="rounded-xl p-2 text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-800"
              aria-label="Close cart"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          <div className="scrollbar-thin flex-1 overflow-y-auto p-5">
            {items.length === 0 ? (
              <div className="flex h-full flex-col items-center justify-center text-center">
                <div className="rounded-3xl bg-orange-50 p-5 text-brand-500 dark:bg-brand-950/30">
                  <ShoppingBag className="h-10 w-10" />
                </div>
                <p className="mt-4 text-sm font-bold text-zinc-800 dark:text-zinc-200">
                  Your cart is empty
                </p>
                <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
                  Explore safe restaurants or ask Genie to build your meal.
                </p>
              </div>
            ) : (
              <div className="space-y-3">
                {items.map((it) => (
                  <div
                    key={it.dish_id}
                    className="rounded-2xl border border-zinc-200 bg-zinc-50/70 p-3.5 dark:border-zinc-800 dark:bg-zinc-900/50"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <p className="text-sm font-bold text-zinc-900 dark:text-zinc-100">{it.name}</p>
                        <p className="font-mono text-[10px] text-zinc-500">
                          {it.dish_id} · {formatINR(it.unit_price_paise)} each
                        </p>
                      </div>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void removeItem(it.dish_id)}
                        className="rounded-lg p-1 text-zinc-400 hover:bg-rose-50 hover:text-rose-600 dark:hover:bg-rose-950/50"
                        aria-label={`Remove ${it.name}`}
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                    <div className="mt-3 flex items-center justify-between">
                      <div className="inline-flex items-center gap-2 rounded-xl border border-zinc-200 bg-white p-1 dark:border-zinc-700 dark:bg-zinc-950">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleQty(it.dish_id, it.quantity - 1)}
                          className="rounded-lg p-1 text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"
                          aria-label="Decrease quantity"
                        >
                          <Minus className="h-3.5 w-3.5" />
                        </button>
                        <span className="min-w-[20px] text-center text-sm font-bold">{it.quantity}</span>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleQty(it.dish_id, it.quantity + 1)}
                          className="rounded-lg p-1 text-brand-600 hover:bg-orange-50 dark:text-brand-400 dark:hover:bg-brand-950/50"
                          aria-label="Increase quantity"
                        >
                          <Plus className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <span className="text-sm font-extrabold text-zinc-900 dark:text-zinc-100">
                        {formatINR(it.line_total_paise)}
                      </span>
                    </div>
                  </div>
                ))}

                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void clearCart()}
                  className="text-xs font-semibold text-zinc-500 hover:text-rose-600 dark:text-zinc-400"
                >
                  Clear cart
                </button>
              </div>
            )}
          </div>

          {items.length > 0 && pricing && (
            <div className="space-y-3 border-t border-zinc-200 bg-zinc-50/70 p-5 dark:border-zinc-800 dark:bg-zinc-900/40">
              <div>
                <label className="mb-1 flex items-center gap-1.5 text-xs font-semibold text-zinc-700 dark:text-zinc-300">
                  <MapPin className="h-3.5 w-3.5 text-brand-500" />
                  Delivery Address
                </label>
                <input
                  type="text"
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  placeholder={`e.g. 12 MG Road, ${user?.profile?.city ?? 'Bengaluru'}`}
                  className="w-full rounded-xl border border-zinc-300 bg-white px-3 py-2 text-sm text-zinc-900 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/20 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-100"
                />
              </div>

              <div className="space-y-1 text-xs">
                <div className="flex justify-between text-zinc-500 dark:text-zinc-400">
                  <span>Subtotal</span>
                  <span>{formatINR(pricing.subtotal_paise)}</span>
                </div>
                <div className="flex justify-between text-zinc-500 dark:text-zinc-400">
                  <span>Taxes (5%)</span>
                  <span>{formatINR(pricing.tax_paise)}</span>
                </div>
                <div className="flex justify-between text-zinc-500 dark:text-zinc-400">
                  <span>Delivery</span>
                  <span>{pricing.delivery_fee_paise === 0 ? 'FREE' : formatINR(pricing.delivery_fee_paise)}</span>
                </div>
                <div className="flex justify-between border-t border-zinc-200 pt-2 text-sm font-extrabold text-zinc-900 dark:border-zinc-700 dark:text-zinc-100">
                  <span>Total</span>
                  <span className="text-brand-600 dark:text-brand-400">{formatINR(pricing.total_paise)}</span>
                </div>
                {pricing.budget_paise !== null && pricing.remaining_budget_paise !== null && (
                  <div
                    className={`flex justify-between pt-1 text-[11px] font-semibold ${
                      pricing.remaining_budget_paise < 0
                        ? 'text-rose-600 dark:text-rose-400'
                        : 'text-emerald-600 dark:text-emerald-400'
                    }`}
                  >
                    <span>Profile budget remaining</span>
                    <span>{formatINR(pricing.remaining_budget_paise)}</span>
                  </div>
                )}
                {cart?.eta_minutes && (
                  <div className="flex items-center gap-1 pt-1 text-[11px] text-zinc-500 dark:text-zinc-400">
                    <Clock className="h-3 w-3 text-brand-500" />
                    Estimated arrival: {cart.eta_minutes} min ({cart.eta_method})
                  </div>
                )}
              </div>

              {error && (
                <div className="rounded-xl bg-rose-50 p-2.5 text-xs font-semibold text-rose-700 dark:bg-rose-950/50 dark:text-rose-300">
                  {error}
                </div>
              )}

              <button
                type="button"
                disabled={busy}
                onClick={() => void handlePreview()}
                className="w-full rounded-2xl bg-gradient-to-r from-brand-500 to-amber-500 px-4 py-3 text-sm font-extrabold text-white shadow-soft transition hover:brightness-105 disabled:opacity-60"
              >
                {busy ? 'Validating guardrails...' : 'Preview Order & Confirm'}
              </button>
            </div>
          )}
        </aside>
      </div>

      <ConfirmOrderModal
        pending={pending}
        submitting={confirmBusy}
        error={confirmError}
        onApprove={() => void handleApprove()}
        onDecline={() => {
          setPending(null);
          setConfirmError(null);
        }}
      />
    </>
  );
};
