import React, { useEffect, useRef, useState } from 'react';
import {
  Bot,
  History,
  MessageSquarePlus,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
  User as UserIcon,
  X,
} from 'lucide-react';
import { ApiError, api } from '../api/client';
import { ConfirmOrderModal } from '../components/ConfirmOrderModal';
import { OrderStatusCard } from '../components/OrderStatusCard';
import { ToolActivityList } from '../components/ToolActivityPill';
import {
  TtsMuteButton,
  VoiceMicButton,
  speakText,
  type GenieLanguage,
} from '../components/VoiceControls';
import { useAuth } from '../context/AuthContext';
import { useCart } from '../context/CartContext';
import type {
  Cart,
  ChatMessage,
  ConversationSummary,
  OrderStatusCardData,
  PendingConfirmation,
  SSEEvent,
  ToolTraceEntry,
} from '../types/api';

const QUICK_PROMPTS = [
  'Find a spicy vegetarian South Indian dish under ₹400',
  'Show me Jain-friendly options with no peanuts',
  'Make it two',
  'Preview my order',
  'Where is my last order?',
];

export const GeniePage: React.FC = () => {
  const { user } = useAuth();
  const { setCartDirect, refreshCart } = useCart();

  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [liveTraces, setLiveTraces] = useState<ToolTraceEntry[]>([]);
  const [liveText, setLiveText] = useState('');
  const [streamError, setStreamError] = useState<string | null>(null);
  const [pending, setPending] = useState<PendingConfirmation | null>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [orderCardsByMsg, setOrderCardsByMsg] = useState<Record<string, OrderStatusCardData>>({});
  const [language, setLanguage] = useState<GenieLanguage>('auto');
  const [ttsMuted, setTtsMuted] = useState(true);
  const [voiceListening, setVoiceListening] = useState(false);
  const [voiceError, setVoiceError] = useState<string | null>(null);

  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, liveText, liveTraces]);

  const loadConversations = async () => {
    try {
      const list = await api.listConversations();
      setConversations(list);
      if (list.length > 0 && !activeId) {
        await selectConversation(list[0].id);
      }
    } catch {
      // handled gracefully
    }
  };

  useEffect(() => {
    void loadConversations();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const selectConversation = async (id: string) => {
    setActiveId(id);
    setStreamError(null);
    setPending(null);
    setHistoryOpen(false);
    try {
      const detail = await api.getConversation(id);
      setMessages(detail.messages);
    } catch {
      setStreamError('Unable to load conversation.');
    }
  };

  const handleNewChat = async () => {
    setStreamError(null);
    setPending(null);
    const created = await api.createConversation('New Genie Chat');
    setConversations((prev) => [
      {
        id: created.id,
        title: created.title,
        status: created.status,
        created_at: created.created_at,
        updated_at: created.updated_at,
      },
      ...prev,
    ]);
    setActiveId(created.id);
    setMessages([]);
  };

  const handleDeleteChat = async (id: string) => {
    await api.deleteConversation(id);
    setConversations((prev) => prev.filter((c) => c.id !== id));
    if (activeId === id) {
      setActiveId(null);
      setMessages([]);
      setPending(null);
    }
  };

  const sendMessage = async (textToSend?: string) => {
    const content = (textToSend ?? input).trim();
    if (!content || streaming) return;
    setStreamError(null);
    setInput('');

    let convId = activeId;
    if (!convId) {
      const created = await api.createConversation(content.slice(0, 48));
      convId = created.id;
      setActiveId(convId);
      setConversations((prev) => [
        {
          id: created.id,
          title: created.title,
          status: created.status,
          created_at: created.created_at,
          updated_at: created.updated_at,
        },
        ...prev,
      ]);
    }

    const userMsg: ChatMessage = {
      id: `local-${Date.now()}`,
      role: 'user',
      content,
      created_at: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, userMsg]);
    setStreaming(true);
    setLiveTraces([]);
    setLiveText('');

    const tracesAcc: ToolTraceEntry[] = [];
    let textAcc = '';
    let metricsAcc: Record<string, unknown> | null = null;
    let latestPreviewSummary: PendingConfirmation['summary'] = undefined;
    let latestOrderCard: OrderStatusCardData | null = null;

    const handleEvent = (ev: SSEEvent) => {
      if (ev.event === 'tool_result') {
        const entry = ev.data as unknown as ToolTraceEntry;
        tracesAcc.push(entry);
        setLiveTraces([...tracesAcc]);
      } else if (ev.event === 'cart_updated') {
        setCartDirect(ev.data as unknown as Cart);
      } else if (ev.event === 'order_preview') {
        latestPreviewSummary = ev.data as unknown as PendingConfirmation['summary'];
      } else if (ev.event === 'confirmation_required') {
        setPending({
          source: 'chat',
          conversation_id: convId!,
          confirmation_id: String(ev.data.confirmation_id ?? ''),
          stage: 'normal',
          cart_version: Number(ev.data.cart_version ?? 0),
          total_paise: Number(ev.data.total_paise ?? 0),
          requires_high_value_confirm: Boolean(ev.data.requires_high_value_confirm),
          expires_at: ev.data.expires_at ? String(ev.data.expires_at) : undefined,
          summary: latestPreviewSummary,
        });
      } else if (ev.event === 'high_value_confirmation_required') {
        setPending((prev) => ({
          source: 'chat',
          conversation_id: convId!,
          confirmation_id: String(ev.data.confirmation_id ?? prev?.confirmation_id ?? ''),
          stage: 'high_value',
          cart_version: Number(ev.data.cart_version ?? prev?.cart_version ?? 0),
          total_paise: Number(ev.data.total_paise ?? prev?.total_paise ?? 0),
          requires_high_value_confirm: true,
          summary: prev?.summary ?? latestPreviewSummary,
        }));
      } else if (ev.event === 'order_placed') {
        setPending(null);
        void refreshCart();
        const o = ev.data;
        if (o && o.id) {
          latestOrderCard = {
            id: String(o.id),
            order_number: o.order_number ? String(o.order_number) : undefined,
            restaurant_name: o.restaurant_name ? String(o.restaurant_name) : null,
            status: String(o.status ?? 'placed'),
            eta_minutes: typeof o.eta_minutes === 'number' ? o.eta_minutes : undefined,
            remaining_eta_minutes:
              typeof o.remaining_eta_minutes === 'number' ? o.remaining_eta_minutes : undefined,
            tracking_mode: 'simulated',
            updated_at: o.updated_at ? String(o.updated_at) : new Date().toISOString(),
          };
        }
      } else if (ev.event === 'order_status') {
        const o = ev.data;
        if (o && o.id) {
          latestOrderCard = {
            id: String(o.id),
            order_number: o.order_number ? String(o.order_number) : undefined,
            restaurant_name: o.restaurant_name ? String(o.restaurant_name) : null,
            status: String(o.status ?? ''),
            eta_minutes: typeof o.eta_minutes === 'number' ? o.eta_minutes : undefined,
            remaining_eta_minutes:
              typeof o.remaining_eta_minutes === 'number' ? o.remaining_eta_minutes : undefined,
            tracking_mode: 'simulated',
            updated_at: o.updated_at ? String(o.updated_at) : new Date().toISOString(),
          };
        }
      } else if (ev.event === 'text_delta') {
        textAcc += String(ev.data.delta ?? '');
        setLiveText(textAcc);
      } else if (ev.event === 'error') {
        setStreamError(`${String(ev.data.message ?? 'Agent error')} (${String(ev.data.code ?? 'ERROR')})`);
      } else if (ev.event === 'done') {
        metricsAcc = (ev.data.metrics as Record<string, unknown>) ?? null;
      }
    };

    try {
      await api.streamChat(
        {
          conversation_id: convId,
          message: content,
          idempotency_key: `web-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
          preferred_language: language,
        },
        handleEvent,
      );
      const asstId = `asst-${Date.now()}`;
      const finalContent = textAcc || 'Completed.';
      setMessages((prev) => [
        ...prev,
        {
          id: asstId,
          role: 'assistant',
          content: finalContent,
          tool_trace: tracesAcc.length ? tracesAcc : null,
          metrics: metricsAcc,
          created_at: new Date().toISOString(),
        },
      ]);
      speakText(finalContent, language, ttsMuted);
      if (latestOrderCard) {
        const captured = latestOrderCard;
        setOrderCardsByMsg((prev) => ({ ...prev, [asstId]: captured }));
      }
      setLiveText('');
      setLiveTraces([]);
      void refreshCart();
    } catch (err) {
      setStreamError(err instanceof ApiError ? err.message : 'Streaming connection failed.');
    } finally {
      setStreaming(false);
    }
  };

  const handleModalApprove = async () => {
    if (!pending || !pending.conversation_id) return;
    setConfirmBusy(true);
    setConfirmError(null);
    try {
      const res = await api.confirmChatOrder({
        conversation_id: pending.conversation_id,
        confirmation_id: pending.confirmation_id,
        stage: pending.stage,
        decision: 'approve',
        idempotency_key: `confirm-${pending.stage}-${Date.now()}`,
      });
      if (res.status === 'high_value_confirmation_required') {
        setPending({
          ...pending,
          stage: 'high_value',
        });
      } else if (res.status === 'placed' && res.order) {
        setPending(null);
        await refreshCart();
        const placedId = `placed-${Date.now()}`;
        const ord = res.order;
        setMessages((prev) => [
          ...prev,
          {
            id: placedId,
            role: 'assistant',
            content: `Order ${ord.order_number} placed successfully! Status: ${ord.status}. ETA: ${ord.eta_minutes} minutes.`,
            created_at: new Date().toISOString(),
          },
        ]);
        setOrderCardsByMsg((prev) => ({
          ...prev,
          [placedId]: {
            id: ord.id,
            order_number: ord.order_number,
            restaurant_name: ord.restaurant_name,
            status: ord.status,
            eta_minutes: ord.eta_minutes,
            remaining_eta_minutes: ord.remaining_eta_minutes ?? ord.eta_minutes,
            tracking_mode: 'simulated',
            updated_at: ord.updated_at,
          },
        }));
      }
    } catch (err) {
      setConfirmError(err instanceof ApiError ? `${err.message} (${err.code})` : 'Confirmation failed.');
    } finally {
      setConfirmBusy(false);
    }
  };

  const handleModalDecline = async () => {
    if (!pending || !pending.conversation_id) {
      setPending(null);
      return;
    }
    setConfirmBusy(true);
    try {
      await api.confirmChatOrder({
        conversation_id: pending.conversation_id,
        confirmation_id: pending.confirmation_id,
        stage: pending.stage,
        decision: 'decline',
      });
    } catch {
      // ignore decline error
    } finally {
      setConfirmBusy(false);
      setPending(null);
      setConfirmError(null);
    }
  };

  return (
    <>
      <div className="mx-auto grid h-[calc(100vh-4rem)] max-w-7xl grid-cols-1 gap-4 px-3 py-4 pb-20 sm:px-6 md:grid-cols-[260px_1fr] md:pb-4">
        {/* Conversation History Sidebar */}
        <aside className="hidden flex-col rounded-3xl border border-zinc-200 bg-white p-3.5 shadow-sm md:flex dark:border-zinc-800 dark:bg-[#171A21]">
          <button
            type="button"
            onClick={() => void handleNewChat()}
            className="mb-3 inline-flex w-full items-center justify-center gap-2 rounded-2xl bg-gradient-to-r from-brand-500 to-amber-500 px-3 py-2.5 text-sm font-bold text-white shadow-sm transition hover:brightness-105"
          >
            <MessageSquarePlus className="h-4 w-4" />
            New Chat
          </button>

          <p className="px-2 pb-2 text-[10px] font-bold uppercase tracking-widest text-zinc-400">
            History
          </p>
          <div className="scrollbar-thin flex-1 space-y-1 overflow-y-auto">
            {conversations.length === 0 ? (
              <p className="px-2 text-xs text-zinc-400">No conversations yet.</p>
            ) : (
              conversations.map((c) => (
                <div
                  key={c.id}
                  className={`group flex items-center justify-between gap-1 rounded-xl px-2.5 py-2 text-xs font-semibold transition ${
                    c.id === activeId
                      ? 'bg-orange-50 text-brand-700 dark:bg-brand-950/50 dark:text-brand-300'
                      : 'text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800'
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => void selectConversation(c.id)}
                    className="flex-1 truncate text-left"
                  >
                    {c.title || 'Genie Chat'}
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDeleteChat(c.id)}
                    className="opacity-0 transition hover:text-rose-600 group-hover:opacity-100"
                    aria-label="Delete conversation"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))
            )}
          </div>
        </aside>

        {/* Main Chat Area */}
        <section className="flex min-h-0 flex-col overflow-hidden rounded-3xl border border-zinc-200 bg-white shadow-card dark:border-zinc-800 dark:bg-[#171A21]">
          <div className="flex items-center justify-between border-b border-zinc-200 px-5 py-3.5 dark:border-zinc-800">
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-brand-500 to-amber-500 text-white">
                <Sparkles className="h-5 w-5" />
              </div>
              <div>
                <h1 className="text-sm font-extrabold text-zinc-900 dark:text-white">
                  Genie AI Ordering Assistant
                </h1>
                <p className="inline-flex items-center gap-1 text-[11px] text-emerald-600 dark:text-emerald-400">
                  <ShieldCheck className="h-3 w-3" />
                  Live MCP · Guardrails active ({user?.profile?.diet ?? 'profile'})
                </p>
              </div>
            </div>
            <div className="flex items-center gap-1.5">
              <select
                value={language}
                onChange={(e) => setLanguage(e.target.value as GenieLanguage)}
                aria-label="Preferred language"
                className="rounded-xl border border-zinc-200 bg-zinc-50 px-2 py-1.5 text-[11px] font-bold text-zinc-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200"
              >
                <option value="auto">Auto</option>
                <option value="en">English</option>
                <option value="tanglish">Tanglish</option>
                <option value="ta">தமிழ்</option>
                <option value="hinglish">Hinglish</option>
                <option value="hi">हिन्दी</option>
              </select>
              <TtsMuteButton muted={ttsMuted} onToggle={() => setTtsMuted((m) => !m)} />
              <div className="flex items-center gap-1.5 md:hidden">
              <button
                type="button"
                onClick={() => setHistoryOpen(true)}
                className="inline-flex items-center gap-1 rounded-xl border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-bold text-zinc-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200"
                aria-label="Open conversation history"
              >
                <History className="h-3.5 w-3.5" />
                History
              </button>
              <button
                type="button"
                onClick={() => void handleNewChat()}
                className="rounded-xl bg-orange-50 px-3 py-1.5 text-xs font-bold text-brand-600 dark:bg-brand-950/50 dark:text-brand-300"
              >
                + New
              </button>
              </div>
            </div>
          </div>

          <div className="scrollbar-thin flex-1 space-y-4 overflow-y-auto p-4 sm:p-5">
            {messages.length === 0 && !streaming && (
              <div className="flex h-full flex-col items-center justify-center py-8 text-center">
                <div className="rounded-3xl bg-orange-50 p-5 text-brand-500 dark:bg-brand-950/40">
                  <Sparkles className="h-10 w-10" />
                </div>
                <h2 className="mt-4 text-lg font-extrabold text-zinc-900 dark:text-white">
                  What sounds good today?
                </h2>
                <p className="mt-1 max-w-md text-xs text-zinc-500 dark:text-zinc-400">
                  I search live menus through MCP, enforce your diet, allergies, and budget, and always ask for explicit confirmation before ordering.
                </p>
                <div className="mt-5 flex max-w-xl flex-wrap justify-center gap-2">
                  {QUICK_PROMPTS.map((q) => (
                    <button
                      key={q}
                      type="button"
                      onClick={() => void sendMessage(q)}
                      className="rounded-full border border-zinc-200 bg-zinc-50 px-3.5 py-1.5 text-xs font-semibold text-zinc-700 transition hover:border-brand-300 hover:bg-orange-50 hover:text-brand-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300 dark:hover:border-brand-600"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((m) => (
              <div
                key={m.id}
                className={`flex gap-3 ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                {m.role !== 'user' && (
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-brand-100 text-brand-600 dark:bg-brand-950/60 dark:text-brand-400">
                    <Bot className="h-4 w-4" />
                  </div>
                )}
                <div className={`max-w-[85%] sm:max-w-[75%] ${m.role === 'user' ? 'items-end' : ''}`}>
                  <div
                    className={`rounded-2xl px-4 py-2.5 text-sm leading-relaxed whitespace-pre-wrap ${
                      m.role === 'user'
                        ? 'bg-gradient-to-r from-brand-500 to-orange-500 text-white shadow-sm'
                        : 'border border-zinc-200 bg-zinc-50 text-zinc-900 dark:border-zinc-800 dark:bg-zinc-900/70 dark:text-zinc-100'
                    }`}
                  >
                    {m.content}
                  </div>
                  {m.tool_trace && m.tool_trace.length > 0 && (
                    <ToolActivityList traces={m.tool_trace} />
                  )}
                  {orderCardsByMsg[m.id] && (
                    <OrderStatusCard data={orderCardsByMsg[m.id]} />
                  )}
                  {m.metrics && typeof m.metrics.latency_ms === 'number' && (
                    <p className="mt-1 px-1 text-[10px] text-zinc-400">
                      {String(m.metrics.provider ?? '')} · {Math.round(Number(m.metrics.latency_ms))}ms
                      {typeof m.metrics.total_tokens === 'number' ? ` · ${m.metrics.total_tokens} tokens` : ''}
                    </p>
                  )}
                </div>
                {m.role === 'user' && (
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-zinc-200 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-200">
                    <UserIcon className="h-4 w-4" />
                  </div>
                )}
              </div>
            ))}

            {streaming && (
              <div className="flex gap-3">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-brand-100 text-brand-600 dark:bg-brand-950/60 dark:text-brand-400">
                  <Bot className="h-4 w-4 animate-pulse" />
                </div>
                <div className="max-w-[80%] space-y-2">
                  <div className="rounded-2xl border border-zinc-200 bg-zinc-50 px-4 py-2.5 text-sm text-zinc-700 dark:border-zinc-800 dark:bg-zinc-900/70 dark:text-zinc-200">
                    {liveText || 'Thinking & checking live menus via MCP...'}
                  </div>
                  {liveTraces.length > 0 && <ToolActivityList traces={liveTraces} />}
                </div>
              </div>
            )}

            {streamError && (
              <div className="rounded-xl bg-rose-50 px-4 py-2.5 text-xs font-semibold text-rose-700 dark:bg-rose-950/50 dark:text-rose-300">
                {streamError}
              </div>
            )}

            <div ref={endRef} />
          </div>

          {(voiceListening || voiceError) && (
            <div
              className={`border-t px-4 py-1.5 text-xs font-semibold ${
                voiceError
                  ? 'border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300'
                  : 'border-brand-200 bg-orange-50 text-brand-700 dark:border-brand-900 dark:bg-brand-950/40 dark:text-brand-300'
              }`}
            >
              {voiceError
                ? voiceError
                : 'Listening... Transcript will appear in the box below so you can review and edit before sending.'}
            </div>
          )}

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void sendMessage();
            }}
            className="flex items-center gap-2 border-t border-zinc-200 p-3.5 dark:border-zinc-800"
          >
            <VoiceMicButton
              language={language}
              disabled={streaming}
              onTranscript={(text) => setInput(text)}
              onStatusChange={({ listening, error }) => {
                setVoiceListening(listening);
                setVoiceError(error);
              }}
            />
            <input
              type="text"
              value={input}
              disabled={streaming}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask in English, Tanglish, or Hinglish (or tap mic)..."
              className="flex-1 rounded-2xl border border-zinc-300 bg-zinc-50 px-4 py-2.5 text-sm focus:border-brand-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-brand-500/20 dark:border-zinc-700 dark:bg-zinc-950"
            />
            <button
              type="submit"
              disabled={streaming || !input.trim()}
              className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-brand-500 text-white shadow-sm transition hover:bg-brand-600 disabled:opacity-50"
              aria-label="Send message"
            >
              <Send className="h-4 w-4" />
            </button>
          </form>
        </section>
      </div>

      <ConfirmOrderModal
        pending={pending}
        submitting={confirmBusy}
        error={confirmError}
        onApprove={() => void handleModalApprove()}
        onDecline={() => void handleModalDecline()}
      />

      {historyOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden">
          <div
            className="fixed inset-0 bg-black/45 backdrop-blur-[2px]"
            onClick={() => setHistoryOpen(false)}
            aria-hidden="true"
          />
          <aside className="relative z-10 flex h-full w-72 max-w-[82vw] flex-col border-r border-zinc-200 bg-white p-4 shadow-2xl dark:border-zinc-800 dark:bg-[#171A21]">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-extrabold text-zinc-900 dark:text-white">
                Conversation History
              </h2>
              <button
                type="button"
                onClick={() => setHistoryOpen(false)}
                className="rounded-lg p-1 text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-800"
                aria-label="Close history"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <button
              type="button"
              onClick={() => {
                setHistoryOpen(false);
                void handleNewChat();
              }}
              className="mb-3 inline-flex w-full items-center justify-center gap-2 rounded-2xl bg-gradient-to-r from-brand-500 to-amber-500 px-3 py-2.5 text-sm font-bold text-white shadow-sm"
            >
              <MessageSquarePlus className="h-4 w-4" />
              New Chat
            </button>
            <div className="scrollbar-thin flex-1 space-y-1 overflow-y-auto">
              {conversations.length === 0 ? (
                <p className="px-2 text-xs text-zinc-400">No conversations yet.</p>
              ) : (
                conversations.map((c) => (
                  <div
                    key={c.id}
                    className={`flex items-center justify-between gap-1 rounded-xl px-2.5 py-2 text-xs font-semibold ${
                      c.id === activeId
                        ? 'bg-orange-50 text-brand-700 dark:bg-brand-950/50 dark:text-brand-300'
                        : 'text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => void selectConversation(c.id)}
                      className="flex-1 truncate text-left"
                    >
                      {c.title || 'Genie Chat'}
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDeleteChat(c.id)}
                      className="p-1 text-zinc-400 hover:text-rose-600"
                      aria-label="Delete conversation"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ))
              )}
            </div>
          </aside>
        </div>
      )}
    </>
  );
};
