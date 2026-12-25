import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Clock, RefreshCw, Wifi, WifiOff, XCircle } from 'lucide-react';
import { ApiError, api } from '../api/client';
import { OrderTimeline } from '../components/OrderTimeline';
import {
  formatINR,
  formatISTDateTime,
  type OrderDetail,
  type OrderStatusEvent,
  type OrderSummary,
  type SSEEvent,
} from '../types/api';

type ConnectionState = 'idle' | 'connecting' | 'live' | 'reconnecting' | 'offline' | 'closed';

const TERMINAL_STATUSES = new Set(['delivered', 'cancelled']);

function mergeHistory(
  existing: OrderStatusEvent[],
  incoming: OrderStatusEvent[] | undefined,
): OrderStatusEvent[] {
  if (!incoming || incoming.length === 0) return existing;
  const byStatus = new Map<string, OrderStatusEvent>();
  for (const ev of existing) byStatus.set(ev.to_status, ev);
  for (const ev of incoming) byStatus.set(ev.to_status, ev);
  return Array.from(byStatus.values()).sort(
    (a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime(),
  );
}

const CONNECTION_BADGE: Record<
  ConnectionState,
  { label: string; className: string; icon: 'live' | 'warn' | 'off' }
> = {
  idle: {
    label: 'Idle',
    className: 'bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300',
    icon: 'off',
  },
  connecting: {
    label: 'Connecting...',
    className: 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300',
    icon: 'warn',
  },
  live: {
    label: 'Live (Simulated)',
    className: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300',
    icon: 'live',
  },
  reconnecting: {
    label: 'Reconnecting...',
    className: 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300',
    icon: 'warn',
  },
  offline: {
    label: 'Offline',
    className: 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300',
    icon: 'off',
  },
  closed: {
    label: 'Finalized',
    className: 'bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300',
    icon: 'off',
  },
};

export const OrdersPage: React.FC = () => {
  const [params] = useSearchParams();
  const [orders, setOrders] = useState<OrderSummary[]>([]);
  const [selected, setSelected] = useState<OrderDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [connState, setConnState] = useState<ConnectionState>('idle');

  const lastEventIdRef = useRef<string | null>(null);
  const selectedStatusRef = useRef<string | null>(null);
  selectedStatusRef.current = selected?.status ?? null;

  const loadOrders = useCallback(
    async (focusId?: string) => {
      setLoading(true);
      setError(null);
      try {
        const res = await api.listOrders();
        setOrders(res.items);
        const targetId = focusId ?? selected?.id ?? res.items[0]?.id;
        if (targetId) {
          const detail = await api.getOrder(targetId);
          setSelected(detail);
        }
      } catch (err) {
        setError(err instanceof ApiError ? err.message : 'Unable to load orders.');
      } finally {
        setLoading(false);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  useEffect(() => {
    void loadOrders(params.get('placed') ?? undefined);
  }, [loadOrders, params]);

  // Real-time SSE subscription for the currently selected non-terminal order
  const selectedId = selected?.id ?? null;

  useEffect(() => {
    if (!selectedId) {
      setConnState('idle');
      return;
    }
    if (selectedStatusRef.current && TERMINAL_STATUSES.has(selectedStatusRef.current)) {
      setConnState('closed');
      return;
    }

    lastEventIdRef.current = null;
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;
    let activeAbort: AbortController | null = null;

    const applyOrderEvent = (ev: SSEEvent) => {
      if (ev.id) {
        lastEventIdRef.current = ev.id;
      }
      if (ev.event === 'heartbeat') {
        setConnState('live');
        return;
      }
      if (ev.event === 'error') {
        setError(String(ev.data.message ?? 'Live tracking error.'));
        return;
      }
      if (ev.event === 'eta_updated') {
        const rem = Number(ev.data.remaining_eta_minutes ?? 0);
        setSelected((prev) =>
          prev && prev.id === selectedId
            ? { ...prev, remaining_eta_minutes: rem }
            : prev,
        );
        setOrders((prev) =>
          prev.map((o) =>
            o.id === selectedId ? { ...o, remaining_eta_minutes: rem } : o,
          ),
        );
        return;
      }

      if (
        ev.event === 'order_snapshot' ||
        ev.event === 'order_status_changed' ||
        ev.event === 'order_delivered' ||
        ev.event === 'order_cancelled'
      ) {
        const nextStatus = String(ev.data.status ?? '');
        const nextCancellable = Boolean(ev.data.cancellable);
        const nextRemaining =
          typeof ev.data.remaining_eta_minutes === 'number'
            ? ev.data.remaining_eta_minutes
            : undefined;
        const incomingHistory = Array.isArray(ev.data.status_history)
          ? (ev.data.status_history as OrderStatusEvent[])
          : undefined;
        const cancelReason =
          typeof ev.data.cancel_reason === 'string' ? ev.data.cancel_reason : null;
        const cancelledAt =
          typeof ev.data.cancelled_at === 'string' ? ev.data.cancelled_at : null;

        setSelected((prev) => {
          if (!prev || prev.id !== selectedId) return prev;
          return {
            ...prev,
            status: nextStatus || prev.status,
            cancellable: nextCancellable,
            remaining_eta_minutes: nextRemaining ?? prev.remaining_eta_minutes,
            cancel_reason: cancelReason ?? prev.cancel_reason,
            cancelled_at: cancelledAt ?? prev.cancelled_at,
            status_history: mergeHistory(prev.status_history, incomingHistory),
          };
        });
        setOrders((prev) =>
          prev.map((o) =>
            o.id === selectedId
              ? {
                  ...o,
                  status: nextStatus || o.status,
                  remaining_eta_minutes: nextRemaining ?? o.remaining_eta_minutes,
                }
              : o,
          ),
        );

        if (TERMINAL_STATUSES.has(nextStatus)) {
          setConnState('closed');
          cancelled = true;
          activeAbort?.abort();
        }
      }
    };

    const connect = async () => {
      if (cancelled) return;
      if (typeof navigator !== 'undefined' && navigator.onLine === false) {
        setConnState('offline');
        return;
      }
      setConnState(attempt === 0 ? 'connecting' : 'reconnecting');
      const controller = new AbortController();
      activeAbort = controller;

      try {
        await api.streamOrderEvents(selectedId, {
          lastEventId: lastEventIdRef.current,
          signal: controller.signal,
          onOpen: () => {
            if (!cancelled) {
              attempt = 0;
              setConnState('live');
            }
          },
          onEvent: applyOrderEvent,
        });
        if (!cancelled) {
          // Server gracefully closed (e.g., max stream lifetime) — reconnect with Last-Event-ID
          attempt = Math.min(attempt + 1, 4);
          const delayMs = Math.min(1000 * 2 ** (attempt - 1), 8000);
          setConnState('reconnecting');
          retryTimer = setTimeout(() => void connect(), delayMs);
        }
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError && (err.status === 401 || err.status === 404)) {
          setConnState('closed');
          setError(err.message);
          return;
        }
        attempt = Math.min(attempt + 1, 4);
        const delayMs = Math.min(1000 * 2 ** (attempt - 1), 10000);
        setConnState(
          typeof navigator !== 'undefined' && !navigator.onLine ? 'offline' : 'reconnecting',
        );
        retryTimer = setTimeout(() => void connect(), delayMs);
      }
    };

    const onOnline = () => {
      if (!cancelled) {
        attempt = 0;
        if (retryTimer) clearTimeout(retryTimer);
        void connect();
      }
    };
    const onOffline = () => {
      if (!cancelled) {
        activeAbort?.abort();
        setConnState('offline');
      }
    };

    window.addEventListener('online', onOnline);
    window.addEventListener('offline', onOffline);
    void connect();

    return () => {
      cancelled = true;
      if (retryTimer) clearTimeout(retryTimer);
      activeAbort?.abort();
      window.removeEventListener('online', onOnline);
      window.removeEventListener('offline', onOffline);
    };
  }, [selectedId]);

  const handleSelect = async (id: string) => {
    setError(null);
    try {
      const detail = await api.getOrder(id);
      setSelected(detail);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to load order detail.');
    }
  };

  const handleCancel = async () => {
    if (!selected) return;
    setCancelling(true);
    setError(null);
    try {
      const updated = await api.cancelOrder(selected.id, 'Cancelled via web app');
      setSelected(updated);
      setOrders((prev) =>
        prev.map((o) =>
          o.id === updated.id
            ? { ...o, status: updated.status, remaining_eta_minutes: 0 }
            : o,
        ),
      );
      setConnState('closed');
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message} (${err.code})` : 'Cancellation failed.');
    } finally {
      setCancelling(false);
    }
  };

  const badge = CONNECTION_BADGE[connState];
  const remainingEta =
    selected && !TERMINAL_STATUSES.has(selected.status)
      ? (selected.remaining_eta_minutes ?? selected.eta_minutes)
      : 0;

  return (
    <div className="mx-auto max-w-6xl space-y-6 px-4 py-6 pb-24 sm:px-6 md:pb-12">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-extrabold text-zinc-900 dark:text-white">Your Orders</h1>
          <p className="text-xs text-zinc-500 dark:text-zinc-400">
            Real-time SSE tracking backed by the deterministic simulated order lifecycle.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span
            data-testid="sse-connection-badge"
            className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-bold ${badge.className}`}
          >
            {badge.icon === 'off' ? (
              <WifiOff className="h-3.5 w-3.5" />
            ) : (
              <Wifi
                className={`h-3.5 w-3.5 ${
                  badge.icon === 'live' ? 'motion-safe:animate-pulse' : ''
                }`}
              />
            )}
            {badge.label}
          </span>
          <button
            type="button"
            onClick={() => void loadOrders()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-300 bg-white px-3.5 py-2 text-xs font-bold hover:bg-zinc-50 dark:border-zinc-700 dark:bg-[#171A21]"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl bg-rose-50 p-3 text-xs font-semibold text-rose-700 dark:bg-rose-950/50 dark:text-rose-300">
          {error}
        </div>
      )}

      {loading && orders.length === 0 ? (
        <div className="h-48 animate-pulse rounded-3xl bg-zinc-200 dark:bg-zinc-900" />
      ) : orders.length === 0 ? (
        <div className="rounded-3xl border border-dashed border-zinc-300 bg-white p-12 text-center dark:border-zinc-700 dark:bg-[#171A21]">
          <p className="text-sm font-bold text-zinc-700 dark:text-zinc-200">No orders yet</p>
          <p className="mt-1 text-xs text-zinc-500">
            Place your first order through Explore or Genie AI.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[320px_1fr]">
          <div className="space-y-2.5">
            {orders.map((o) => (
              <button
                key={o.id}
                type="button"
                onClick={() => void handleSelect(o.id)}
                className={`w-full rounded-2xl border p-4 text-left transition ${
                  selected?.id === o.id
                    ? 'border-brand-500 bg-orange-50 shadow-sm dark:border-brand-500 dark:bg-brand-950/30'
                    : 'border-zinc-200 bg-white hover:border-zinc-300 dark:border-zinc-800 dark:bg-[#171A21]'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold text-brand-600 dark:text-brand-400">
                    {o.order_number}
                  </span>
                  <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[10px] font-bold uppercase text-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">
                    {o.status.replace(/_/g, ' ')}
                  </span>
                </div>
                <p className="mt-1 text-sm font-bold text-zinc-900 dark:text-zinc-100">
                  {o.restaurant_name ?? o.restaurant_id}
                </p>
                <div className="mt-2 flex items-center justify-between text-xs text-zinc-500">
                  <span>
                    {o.item_count} {o.item_count === 1 ? 'item' : 'items'} ·{' '}
                    {TERMINAL_STATUSES.has(o.status)
                      ? o.status.replace(/_/g, ' ')
                      : `ETA ~${o.remaining_eta_minutes ?? o.eta_minutes}m`}
                  </span>
                  <span className="font-extrabold text-zinc-900 dark:text-zinc-100">
                    {formatINR(o.total_paise)}
                  </span>
                </div>
              </button>
            ))}
          </div>

          {selected && (
            <div className="space-y-5 rounded-3xl border border-zinc-200 bg-white p-6 shadow-card dark:border-zinc-800 dark:bg-[#171A21]">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-bold text-brand-600 dark:text-brand-400">
                      {selected.order_number}
                    </span>
                    <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[10px] font-bold uppercase text-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">
                      {selected.status.replace(/_/g, ' ')}
                    </span>
                  </div>
                  <h2 className="mt-1 text-xl font-extrabold text-zinc-900 dark:text-white">
                    {selected.restaurant_name ?? selected.restaurant_id}
                  </h2>
                  <p className="mt-0.5 text-xs text-zinc-500">
                    Placed {formatISTDateTime(selected.created_at)} · Delivering to{' '}
                    {selected.delivery_address}
                  </p>
                  {!TERMINAL_STATUSES.has(selected.status) && (
                    <p className="mt-1.5 inline-flex items-center gap-1 rounded-full bg-orange-50 px-2.5 py-0.5 text-xs font-bold text-brand-700 dark:bg-brand-950/50 dark:text-brand-300">
                      <Clock className="h-3.5 w-3.5" />
                      Estimated remaining: {remainingEta} min (simulated)
                    </p>
                  )}
                </div>
                {selected.cancellable && (
                  <button
                    type="button"
                    disabled={cancelling}
                    onClick={() => void handleCancel()}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-rose-50 px-3.5 py-2 text-xs font-bold text-rose-700 ring-1 ring-rose-200 hover:bg-rose-100 disabled:opacity-50 dark:bg-rose-950/50 dark:text-rose-300 dark:ring-rose-800"
                  >
                    <XCircle className="h-4 w-4" />
                    {cancelling ? 'Cancelling...' : 'Cancel Order'}
                  </button>
                )}
              </div>

              <OrderTimeline status={selected.status} history={selected.status_history} />

              <div className="rounded-2xl border border-zinc-200 p-4 dark:border-zinc-800">
                <h3 className="mb-2 text-xs font-bold uppercase tracking-wider text-zinc-400">
                  Items
                </h3>
                <div className="space-y-2 text-sm">
                  {selected.items.map((it) => (
                    <div key={it.dish_id} className="flex justify-between">
                      <span>
                        <span className="font-bold text-brand-600">{it.quantity}×</span>{' '}
                        {it.dish_name_snapshot}{' '}
                        <span className="font-mono text-[10px] text-zinc-400">{it.dish_id}</span>
                      </span>
                      <span className="font-semibold">{formatINR(it.line_total_paise)}</span>
                    </div>
                  ))}
                </div>
                <div className="mt-3 space-y-1 border-t border-zinc-200 pt-3 text-xs dark:border-zinc-800">
                  <div className="flex justify-between text-zinc-500">
                    <span>Subtotal</span>
                    <span>{formatINR(selected.pricing.subtotal_paise)}</span>
                  </div>
                  <div className="flex justify-between text-zinc-500">
                    <span>Taxes</span>
                    <span>{formatINR(selected.pricing.tax_paise)}</span>
                  </div>
                  <div className="flex justify-between text-zinc-500">
                    <span>Delivery</span>
                    <span>
                      {selected.pricing.delivery_fee_paise === 0
                        ? 'FREE'
                        : formatINR(selected.pricing.delivery_fee_paise)}
                    </span>
                  </div>
                  <div className="flex justify-between pt-1 text-sm font-extrabold">
                    <span>Total Paid</span>
                    <span className="text-brand-600 dark:text-brand-400">
                      {formatINR(selected.pricing.total_paise)}
                    </span>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
