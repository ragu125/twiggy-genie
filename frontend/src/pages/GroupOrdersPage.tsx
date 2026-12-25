import React, { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  Check,
  Copy,
  Eye,
  EyeOff,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
  UserPlus,
  Users,
} from 'lucide-react';
import { ApiError, api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { formatINR, formatISTTime, type Dish, type RestaurantSummary } from '../types/api';

interface GroupMemberView {
  user_id: string;
  display_name: string;
  role: 'owner' | 'member';
  diet_label: string;
  has_allergen_restrictions: boolean;
  personal_subtotal_paise: number;
  estimated_share_paise: number;
}

interface GroupItemView {
  id: string;
  dish_id: string;
  name: string;
  quantity: number;
  line_total_paise: number;
  is_shared: boolean;
  added_by_name: string;
  can_edit: boolean;
  shared_member_conflict_count: number;
}

interface GroupView {
  id: string;
  title: string;
  is_owner: boolean;
  restaurant_id: string | null;
  restaurant_name: string | null;
  city: string;
  status: 'open' | 'checked_out' | 'closed';
  cart_version: number;
  shared_budget_paise: number | null;
  invite_expires_at: string;
  placed_order_id: string | null;
  eta_minutes: number | null;
  members: GroupMemberView[];
  items: GroupItemView[];
  pricing: {
    subtotal_paise: number;
    tax_paise: number;
    delivery_fee_paise: number;
    total_paise: number;
    remaining_budget_paise: number | null;
    requires_high_value_confirm: boolean;
  } | null;
  cost_split_note: string;
  invite_code?: string;
}

export const GroupOrdersPage: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();

  const [groups, setGroups] = useState<GroupView[]>([]);
  const [selected, setSelected] = useState<GroupView | null>(null);
  const [inviteCodeVisible, setInviteCodeVisible] = useState<string | null>(null);
  const [revealInvite, setRevealInvite] = useState(false);
  const [copied, setCopied] = useState(false);

  const [newTitle, setNewTitle] = useState('');
  const [newBudget, setNewBudget] = useState('1500');
  const [joinCode, setJoinCode] = useState('');
  const [address, setAddress] = useState(user?.profile?.default_address ?? '');

  const [restaurants, setRestaurants] = useState<RestaurantSummary[]>([]);
  const [pickedRestId, setPickedRestId] = useState('');
  const [menuDishes, setMenuDishes] = useState<Dish[]>([]);
  const [isShared, setIsShared] = useState(false);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [pendingPreview, setPendingPreview] = useState<{
    confirmation_id: string;
    high_value_challenge: string | null;
    requires_high_value_confirm: boolean;
    stage: 'normal' | 'high_value';
    total_paise: number;
    expires_at: string;
  } | null>(null);

  const loadGroups = useCallback(async (focusId?: string) => {
    try {
      const list = (await api.listGroups()) as unknown as GroupView[];
      setGroups(list);
      const target = focusId ?? selected?.id ?? list[0]?.id;
      if (target) {
        const found = list.find((g) => g.id === target);
        if (found) setSelected(found);
      }
    } catch {
      // handled gracefully
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    void loadGroups();
  }, [loadGroups]);

  useEffect(() => {
    if (!selected) return;
    const loadMenuOpts = async () => {
      try {
        const rests = await api.listRestaurants({ city: selected.city, open_only: true, limit: 15 });
        setRestaurants(rests.items);
        const rid = selected.restaurant_id ?? pickedRestId ?? rests.items[0]?.id ?? '';
        setPickedRestId(rid);
        if (rid) {
          const menu = await api.getMenu(rid, { limit: 12 });
          setMenuDishes(menu.items);
        }
      } catch {
        setMenuDishes([]);
      }
    };
    void loadMenuOpts();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected?.id, selected?.restaurant_id, pickedRestId]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim()) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const created = (await api.createGroup({
        title: newTitle.trim(),
        city: user?.profile?.city ?? 'Bengaluru',
        shared_budget_inr: newBudget ? Number(newBudget) : undefined,
      })) as unknown as GroupView;
      setInviteCodeVisible(created.invite_code ?? null);
      setRevealInvite(false);
      setNewTitle('');
      setSelected(created);
      await loadGroups(created.id);
      setNotice('Group order created! Share the expiring invite code with friends.');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to create group.');
    } finally {
      setBusy(false);
    }
  };

  const handleJoin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!joinCode.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const joined = (await api.joinGroup(joinCode.trim())) as unknown as GroupView;
      setJoinCode('');
      setSelected(joined);
      await loadGroups(joined.id);
      setNotice(`Joined group "${joined.title}"!`);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message} (${err.code})` : 'Invalid invite code.');
    } finally {
      setBusy(false);
    }
  };

  const handleRotateInvite = async () => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.rotateGroupInvite(selected.id);
      setInviteCodeVisible(res.invite_code);
      setRevealInvite(false);
      setNotice('Generated a fresh expiring invite code.');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to rotate invite.');
    } finally {
      setBusy(false);
    }
  };

  const handleAddDish = async (dishId: string) => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      const updated = (await api.addGroupItem(selected.id, {
        dish_id: dishId,
        quantity: 1,
        is_shared: isShared,
      })) as unknown as GroupView;
      setSelected(updated);
      setGroups((prev) => prev.map((g) => (g.id === updated.id ? updated : g)));
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message} (${err.code})` : 'Could not add dish.');
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveItem = async (itemId: string) => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      const updated = (await api.removeGroupItem(selected.id, itemId)) as unknown as GroupView;
      setSelected(updated);
      setGroups((prev) => prev.map((g) => (g.id === updated.id ? updated : g)));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not remove item.');
    } finally {
      setBusy(false);
    }
  };

  const handlePreviewCheckout = async () => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      const addr = address.trim() || user?.profile?.default_address || `${selected.city} Office`;
      const prev = await api.previewGroupCheckout(selected.id, addr);
      setPendingPreview({
        confirmation_id: prev.confirmation_id,
        high_value_challenge: prev.high_value_challenge,
        requires_high_value_confirm: prev.requires_high_value_confirm,
        stage: 'normal',
        total_paise: prev.total_paise,
        expires_at: prev.expires_at,
      });
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message} (${err.code})` : 'Preview failed.');
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmCheckout = async () => {
    if (!selected || !pendingPreview) return;
    if (pendingPreview.stage === 'normal' && pendingPreview.requires_high_value_confirm) {
      setPendingPreview({ ...pendingPreview, stage: 'high_value' });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      if (pendingPreview.stage === 'high_value' && pendingPreview.high_value_challenge) {
        await api.confirmGroupHighValue(
          selected.id,
          pendingPreview.confirmation_id,
          pendingPreview.high_value_challenge,
        );
      }
      const placed = await api.placeGroupCheckout(selected.id, pendingPreview.confirmation_id);
      setPendingPreview(null);
      navigate(`/orders?placed=${encodeURIComponent(placed.order_id)}`);
    } catch (err) {
      setError(err instanceof ApiError ? `${err.message} (${err.code})` : 'Checkout failed.');
    } finally {
      setBusy(false);
    }
  };

  const maskedInvite = inviteCodeVisible
    ? `${inviteCodeVisible.slice(0, 7)}••••••••${inviteCodeVisible.slice(-4)}`
    : '';

  return (
    <div className="mx-auto max-w-7xl space-y-6 px-4 py-6 pb-24 sm:px-6 md:pb-12">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-extrabold text-zinc-900 dark:text-white">
          <Users className="h-6 w-6 text-brand-500" />
          Collaborative Group Orders
        </h1>
        <p className="text-xs text-zinc-500 dark:text-zinc-400">
          Share an expiring invite code, enforce every member&apos;s own dietary/allergen safety, split costs transparently, and require owner-only checkout confirmation.
        </p>
      </div>

      {/* Create & Join Forms */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <form
          onSubmit={(e) => void handleCreate(e)}
          className="space-y-3 rounded-3xl border border-zinc-200 bg-white p-5 shadow-sm dark:border-zinc-800 dark:bg-[#171A21]"
        >
          <h2 className="text-sm font-extrabold">Create a Group Order</h2>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_130px]">
            <input
              type="text"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              placeholder="e.g. Friday Team Lunch"
              className="rounded-xl border border-zinc-300 bg-zinc-50 px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
            />
            <input
              type="number"
              min={1}
              value={newBudget}
              onChange={(e) => setNewBudget(e.target.value)}
              placeholder="Budget (₹)"
              className="rounded-xl border border-zinc-300 bg-zinc-50 px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
            />
          </div>
          <button
            type="submit"
            disabled={busy || !newTitle.trim()}
            className="inline-flex items-center gap-1.5 rounded-xl bg-brand-500 px-4 py-2 text-xs font-bold text-white hover:bg-brand-600 disabled:opacity-50"
          >
            <Plus className="h-4 w-4" />
            Create Group
          </button>
        </form>

        <form
          onSubmit={(e) => void handleJoin(e)}
          className="space-y-3 rounded-3xl border border-zinc-200 bg-white p-5 shadow-sm dark:border-zinc-800 dark:bg-[#171A21]"
        >
          <h2 className="text-sm font-extrabold">Join with Invite Code</h2>
          <input
            type="text"
            value={joinCode}
            onChange={(e) => setJoinCode(e.target.value)}
            placeholder="Paste grp_... code"
            className="w-full rounded-xl border border-zinc-300 bg-zinc-50 px-3 py-2 font-mono text-sm dark:border-zinc-700 dark:bg-zinc-950"
          />
          <button
            type="submit"
            disabled={busy || !joinCode.trim()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-brand-400 bg-orange-50 px-4 py-2 text-xs font-bold text-brand-700 hover:bg-orange-100 disabled:opacity-50 dark:border-brand-700 dark:bg-brand-950/40 dark:text-brand-300"
          >
            <UserPlus className="h-4 w-4" />
            Join Group
          </button>
        </form>
      </div>

      {error && (
        <div className="rounded-xl bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-700 dark:bg-rose-950/50 dark:text-rose-300">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-xl bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">
          {notice}
        </div>
      )}

      {inviteCodeVisible && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-brand-300 bg-orange-50 p-3.5 text-xs dark:border-brand-800 dark:bg-brand-950/30">
          <div>
            <span className="font-bold text-brand-800 dark:text-brand-200">Active Invite Code: </span>
            <code className="font-mono font-bold">{revealInvite ? inviteCodeVisible : maskedInvite}</code>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setRevealInvite((r) => !r)}
              className="rounded-lg bg-white p-1.5 dark:bg-zinc-900"
              aria-label="Toggle invite visibility"
            >
              {revealInvite ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
            </button>
            <button
              type="button"
              onClick={() => {
                void navigator.clipboard.writeText(inviteCodeVisible);
                setCopied(true);
                setTimeout(() => setCopied(false), 1500);
              }}
              className="inline-flex items-center gap-1 rounded-lg bg-brand-500 px-2.5 py-1.5 font-bold text-white"
            >
              {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
        </div>
      )}

      {groups.length === 0 ? (
        <div className="rounded-3xl border border-dashed border-zinc-300 bg-white p-10 text-center text-sm text-zinc-500 dark:border-zinc-700 dark:bg-[#171A21]">
          No group orders yet. Create one above or join using an invite code.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[260px_1fr]">
          <div className="space-y-2">
            {groups.map((g) => (
              <button
                key={g.id}
                type="button"
                onClick={() => { setSelected(g); setInviteCodeVisible(null); setError(null); }}
                className={`w-full rounded-2xl border p-3.5 text-left transition ${
                  selected?.id === g.id
                    ? 'border-brand-500 bg-orange-50 text-zinc-900 dark:border-brand-500 dark:bg-orange-950/40 dark:text-white'
                    : 'border-zinc-200 bg-white text-zinc-800 dark:border-zinc-800 dark:bg-[#171A21] dark:text-zinc-100'
                }`}
              >
                <p className="text-sm font-bold">{g.title}</p>
                <p className="text-[11px] text-zinc-500">
                  {g.members.length} members · v{g.cart_version} · {g.status}
                </p>
              </button>
            ))}
          </div>

          {selected && (
            <div className="space-y-5 rounded-3xl border border-zinc-200 bg-white p-5 shadow-card dark:border-zinc-800 dark:bg-[#171A21]">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h2 className="text-xl font-extrabold">{selected.title}</h2>
                  <p className="text-xs text-zinc-500">
                    {selected.city} · {selected.restaurant_name ?? 'Any restaurant'} · Invite expires{' '}
                    {formatISTTime(selected.invite_expires_at)}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {selected.is_owner && selected.status === 'open' && (
                    <button
                      type="button"
                      onClick={() => void handleRotateInvite()}
                      className="inline-flex items-center gap-1 rounded-xl border border-zinc-300 px-3 py-1.5 text-xs font-bold dark:border-zinc-700"
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                      New Invite
                    </button>
                  )}
                  <span className="rounded-full bg-zinc-100 px-2.5 py-1 text-[11px] font-bold uppercase dark:bg-zinc-800">
                    {selected.status}
                  </span>
                </div>
              </div>

              {/* Members & Cost Split */}
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {selected.members.map((m) => (
                  <div
                    key={m.user_id}
                    className="flex items-center justify-between rounded-2xl border border-zinc-200 bg-zinc-50/60 p-3 text-xs dark:border-zinc-800 dark:bg-zinc-900/50"
                  >
                    <div>
                      <p className="font-bold">
                        {m.display_name}{' '}
                        <span className="rounded bg-orange-100 px-1.5 py-0.5 text-[10px] uppercase text-brand-700 dark:bg-brand-950/60 dark:text-brand-300">
                          {m.role}
                        </span>
                      </p>
                      <p className="text-[11px] text-zinc-500">
                        {m.diet_label}
                        {m.has_allergen_restrictions ? ' · Allergen filter active' : ''}
                      </p>
                    </div>
                    <div className="text-right">
                      <p className="font-extrabold">{formatINR(m.estimated_share_paise)}</p>
                      <p className="text-[10px] text-zinc-400">est. share</p>
                    </div>
                  </div>
                ))}
              </div>

              {/* Shared Cart Items */}
              <div className="space-y-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-zinc-400">
                  Shared Cart Contributions ({selected.items.length})
                </h3>
                {selected.items.length === 0 ? (
                  <p className="text-xs text-zinc-500">No items added yet.</p>
                ) : (
                  selected.items.map((it) => (
                    <div
                      key={it.id}
                      className="flex items-center justify-between gap-2 rounded-2xl border border-zinc-200 p-3 text-sm dark:border-zinc-800"
                    >
                      <div>
                        <p className="font-bold">
                          <span className="text-brand-600">{it.quantity}×</span> {it.name}{' '}
                          <span className="font-mono text-[10px] text-zinc-400">{it.dish_id}</span>
                          <span
                            className={`ml-2 rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              it.is_shared
                                ? 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300'
                                : 'bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300'
                            }`}
                          >
                            {it.is_shared ? 'Shared' : it.added_by_name}
                          </span>
                        </p>
                        {it.shared_member_conflict_count > 0 && (
                          <p className="mt-0.5 inline-flex items-center gap-1 text-[11px] font-semibold text-amber-700 dark:text-amber-300">
                            <AlertTriangle className="h-3 w-3" />
                            Incompatible with {it.shared_member_conflict_count} member diet/allergy profile(s)
                          </p>
                        )}
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="font-extrabold">{formatINR(it.line_total_paise)}</span>
                        {it.can_edit && selected.status === 'open' && (
                          <button
                            type="button"
                            onClick={() => void handleRemoveItem(it.id)}
                            className="rounded-lg p-1 text-zinc-400 hover:bg-rose-50 hover:text-rose-600"
                            aria-label={`Remove ${it.name}`}
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>

              {/* Add Dishes Picker */}
              {selected.status === 'open' && (
                <div className="space-y-2.5 rounded-2xl border border-zinc-200 bg-zinc-50/70 p-4 dark:border-zinc-800 dark:bg-zinc-900/40">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-bold">Add Contribution (your diet/allergens enforced)</span>
                    <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-semibold">
                      <input
                        type="checkbox"
                        checked={isShared}
                        onChange={(e) => setIsShared(e.target.checked)}
                        className="accent-brand-500"
                      />
                      Mark as Shared Dish
                    </label>
                  </div>
                  {!selected.restaurant_id && (
                    <select
                      value={pickedRestId}
                      onChange={(e) => setPickedRestId(e.target.value)}
                      className="w-full rounded-xl border border-zinc-300 bg-white px-3 py-2 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                      aria-label="Choose restaurant"
                    >
                      {restaurants.map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.name} ({r.cuisine})
                        </option>
                      ))}
                    </select>
                  )}
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {menuDishes.slice(0, 6).map((d) => (
                      <div
                        key={d.id}
                        className="flex items-center justify-between rounded-xl bg-white p-2.5 text-xs shadow-sm dark:bg-zinc-950"
                      >
                        <div className="truncate pr-2">
                          <p className="truncate font-bold">{d.name}</p>
                          <p className="text-[10px] text-zinc-500">
                            {d.id} · {formatINR(d.price_paise)}
                          </p>
                        </div>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleAddDish(d.id)}
                          className="shrink-0 rounded-lg bg-brand-500 px-2.5 py-1 font-bold text-white hover:bg-brand-600 disabled:opacity-50"
                        >
                          Add
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Totals & Owner Checkout */}
              {selected.pricing && (
                <div className="space-y-3 border-t border-zinc-200 pt-4 dark:border-zinc-800">
                  <div className="flex flex-wrap items-center justify-between text-sm font-extrabold">
                    <span>Shared Total (incl. tax & delivery)</span>
                    <span className="text-brand-600">{formatINR(selected.pricing.total_paise)}</span>
                  </div>
                  {selected.shared_budget_paise !== null && selected.pricing.remaining_budget_paise !== null && (
                    <p
                      className={`text-xs font-semibold ${
                        selected.pricing.remaining_budget_paise < 0 ? 'text-rose-600' : 'text-emerald-600'
                      }`}
                    >
                      Shared budget: {formatINR(selected.shared_budget_paise)} · Remaining:{' '}
                      {formatINR(selected.pricing.remaining_budget_paise)}
                    </p>
                  )}
                  <p className="text-[11px] text-zinc-500">{selected.cost_split_note}</p>

                  {selected.is_owner && selected.status === 'open' && (
                    <div className="flex flex-col gap-2 sm:flex-row">
                      <input
                        type="text"
                        value={address}
                        onChange={(e) => setAddress(e.target.value)}
                        placeholder="Delivery address for group order"
                        className="flex-1 rounded-xl border border-zinc-300 bg-white px-3 py-2 text-xs dark:border-zinc-700 dark:bg-zinc-950"
                      />
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handlePreviewCheckout()}
                        className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-gradient-to-r from-brand-500 to-amber-500 px-4 py-2 text-xs font-extrabold text-white shadow-sm"
                      >
                        <ShieldCheck className="h-4 w-4" />
                        Owner Checkout Preview
                      </button>
                    </div>
                  )}
                </div>
              )}

              {selected.placed_order_id && (
                <button
                  type="button"
                  onClick={() => navigate(`/orders?placed=${encodeURIComponent(selected.placed_order_id!)}`)}
                  className="rounded-xl bg-emerald-600 px-4 py-2 text-xs font-bold text-white"
                >
                  Track Placed Group Order →
                </button>
              )}
            </div>
          )}
        </div>
      )}

      {/* Owner Group Confirmation Modal */}
      {pendingPreview && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
        >
          <div className="w-full max-w-md space-y-4 rounded-3xl bg-white p-6 shadow-2xl dark:bg-[#171A21]">
            <h2 className="text-lg font-extrabold">
              {pendingPreview.stage === 'high_value'
                ? 'High-Value Group Order (Step 2 of 2)'
                : 'Confirm Group Checkout'}
            </h2>
            <p className="text-sm text-zinc-600 dark:text-zinc-300">
              Total payable: <strong className="text-brand-600">{formatINR(pendingPreview.total_paise)}</strong>. Expires at{' '}
              <strong>{formatISTTime(pendingPreview.expires_at)}</strong>.
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setPendingPreview(null)}
                className="rounded-xl border border-zinc-300 px-4 py-2 text-xs font-bold dark:border-zinc-700"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleConfirmCheckout()}
                className="rounded-xl bg-brand-500 px-4 py-2 text-xs font-extrabold text-white"
              >
                {pendingPreview.stage === 'high_value'
                  ? 'Confirm High-Value Group Order'
                  : pendingPreview.requires_high_value_confirm
                    ? 'Approve Step 1 of 2'
                    : 'Confirm & Place Group Order'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
