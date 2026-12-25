import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowLeft,
  Check,
  Code2,
  Copy,
  Eye,
  EyeOff,
  KeyRound,
  Plug,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { ApiError, api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import type { DietType } from '../types/api';

const MCP_TOOLS = [
  { name: 'search_restaurants', mode: 'Read-only', params: 'city?, restaurant_name?, cuisine?, dish_name?, diet?, exclude_allergens?, max_price?, min_rating?, max_eta_minutes?, min_spice?, max_spice?, jain_only?, open_only?, limit?, offset?' },
  { name: 'get_menu', mode: 'Read-only', params: 'restaurant_id, dish_name?, diet?, exclude_allergens?, jain_only?, min_price?, max_price?, min_rating?, min_spice?, max_spice?, max_eta_minutes?, limit?, offset?' },
  { name: 'add_to_cart', mode: 'Mutating', params: 'dish_id, quantity=1, action=("add"|"set_quantity"|"remove"|"replace"), replace_dish_id?, expected_version?, request_diet?, extra_allergens?, max_budget?, max_eta_minutes?' },
  { name: 'view_cart', mode: 'Read-only', params: '(no args — scoped to verified JWT user)' },
  { name: 'preview_order', mode: 'Mutating', params: 'delivery_address?, delivery_lat?, delivery_lng?, max_budget?, request_diet?, extra_allergens?, max_eta_minutes?' },
  { name: 'place_order', mode: 'Destructive', params: 'confirmation_id, high_value_challenge? (required only above ₹2,000)' },
  { name: 'track_order', mode: 'Read-only', params: 'order_id (UUID)' },
  { name: 'cancel_order', mode: 'Destructive', params: 'order_id (UUID), reason?' },
];

const PYTHON_SNIPPET = `import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import (
    create_mcp_http_client,
    streamable_http_client,
)

async def main(token: str) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    async with create_mcp_http_client(
        headers=headers
    ) as http_client:
        async with streamable_http_client(
            "http://127.0.0.1:8000/mcp",
            http_client=http_client,
        ) as (read, write):
            async with ClientSession(read, write) as s:
                await s.initialize()
                tools = await s.list_tools()
                print([t.name for t in tools.tools])
                res = await s.call_tool(
                    "search_restaurants",
                    {"city": "Bengaluru"},
                )
                print(res.structured_content)

asyncio.run(main("<BEARER_TOKEN>"))`;

const CURL_SNIPPET = `curl -X POST http://127.0.0.1:8000/api/eval/token \\
  -H "Content-Type: application/json" \\
  -d '{"diet":"veg","allergens":["peanut"],"city":"Chennai","budget":500}'`;

export const McpConnectPage: React.FC = () => {
  const { user } = useAuth();
  const [diet, setDiet] = useState<DietType>('veg');
  const [city, setCity] = useState('Bengaluru');
  const [budget, setBudget] = useState('500');
  const [allergens, setAllergens] = useState('peanut');
  const [generatedToken, setGeneratedToken] = useState<string | null>(null);
  const [reveal, setReveal] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const copyText = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(null), 1800);
    } catch {
      // clipboard blocked in some headless modes
    }
  };

  const handleGenerate = async () => {
    setBusy(true);
    setError(null);
    try {
      const cleaned = allergens
        .split(',')
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean);
      const res = await api.evalToken({
        diet,
        city,
        allergens: cleaned,
        budget: budget ? Number(budget) : undefined,
      });
      setGeneratedToken(res.token);
      setReveal(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to generate eval token.');
    } finally {
      setBusy(false);
    }
  };

  const maskedToken = generatedToken
    ? `${generatedToken.slice(0, 10)}••••••••••••••••••••${generatedToken.slice(-6)}`
    : '';

  return (
    <div className="mx-auto max-w-6xl space-y-6 px-4 py-6 pb-24 sm:px-6 md:pb-12">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          {!user && (
            <Link
              to="/"
              className="mb-2 inline-flex items-center gap-1 text-xs font-semibold text-zinc-500 hover:text-brand-600"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Back to Landing
            </Link>
          )}
          <h1 className="flex items-center gap-2 text-2xl font-extrabold text-zinc-900 dark:text-white">
            <Plug className="h-6 w-6 text-brand-500" />
            MCP Connect & Developer Docs
          </h1>
          <p className="mt-1 text-sm text-zinc-500 dark:text-zinc-400">
            Official Python MCP SDK (<code className="font-mono text-xs">mcp==2.4.1</code>) · Stateless Streamable HTTP · Endpoint{' '}
            <code className="rounded bg-zinc-200/70 px-1.5 py-0.5 font-mono text-xs dark:bg-zinc-800">
              http://localhost:8000/mcp
            </code>
          </p>
        </div>
        {!user && (
          <Link
            to="/auth"
            className="rounded-xl bg-brand-500 px-4 py-2 text-sm font-bold text-white hover:bg-brand-600"
          >
            Sign In to App
          </Link>
        )}
      </div>

      {/* Interactive Token Mint */}
      <section className="rounded-3xl border border-zinc-200 bg-white p-6 shadow-card dark:border-zinc-800 dark:bg-[#171A21]">
        <div className="flex items-center gap-2">
          <KeyRound className="h-5 w-5 text-brand-500" />
          <h2 className="text-base font-extrabold text-zinc-900 dark:text-white">
            1. Generate an Isolated Evaluation Bearer Token
          </h2>
        </div>
        <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
          Calls live <code className="font-mono">POST /api/eval/token</code> and provisions a fresh non-admin isolated user with your chosen dietary constraints.
        </p>

        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-4">
          <select
            value={city}
            onChange={(e) => setCity(e.target.value)}
            className="rounded-xl border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
            aria-label="Eval city"
          >
            {['Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune'].map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
          <select
            value={diet}
            onChange={(e) => setDiet(e.target.value as DietType)}
            className="rounded-xl border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
            aria-label="Eval diet"
          >
            <option value="veg">veg</option>
            <option value="jain">jain</option>
            <option value="eggetarian">eggetarian</option>
            <option value="nonveg">nonveg</option>
          </select>
          <input
            type="text"
            value={allergens}
            onChange={(e) => setAllergens(e.target.value)}
            placeholder="Allergens (comma-sep)"
            className="rounded-xl border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
          />
          <input
            type="number"
            min={1}
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
            placeholder="Budget (INR)"
            className="rounded-xl border border-zinc-300 bg-white px-3 py-2 text-sm dark:border-zinc-700 dark:bg-zinc-950"
          />
        </div>

        <button
          type="button"
          disabled={busy}
          onClick={() => void handleGenerate()}
          className="mt-4 inline-flex items-center gap-2 rounded-2xl bg-brand-500 px-5 py-2.5 text-sm font-bold text-white transition hover:bg-brand-600 disabled:opacity-60"
        >
          <Sparkles className="h-4 w-4" />
          {busy ? 'Generating...' : 'Generate Isolated Token'}
        </button>

        {error && (
          <p className="mt-3 rounded-xl bg-rose-50 p-2.5 text-xs font-semibold text-rose-700 dark:bg-rose-950/50 dark:text-rose-300">
            {error}
          </p>
        )}

        {generatedToken && (
          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-emerald-200 bg-emerald-50 p-3.5 dark:border-emerald-900 dark:bg-emerald-950/30">
            <code className="break-all font-mono text-xs text-emerald-900 dark:text-emerald-200">
              {reveal ? generatedToken : maskedToken}
            </code>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setReveal((r) => !r)}
                className="rounded-lg bg-white p-1.5 text-zinc-700 shadow-sm dark:bg-zinc-900 dark:text-zinc-200"
                aria-label={reveal ? 'Hide token' : 'Reveal token'}
              >
                {reveal ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
              <button
                type="button"
                onClick={() => void copyText('token', generatedToken)}
                className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1.5 text-xs font-bold text-white"
              >
                {copiedKey === 'token' ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                {copiedKey === 'token' ? 'Copied' : 'Copy'}
              </button>
            </div>
          </div>
        )}
      </section>

      {/* 8 Mandatory MCP Tools */}
      <section className="rounded-3xl border border-zinc-200 bg-white p-6 shadow-card dark:border-zinc-800 dark:bg-[#171A21]">
        <h2 className="text-base font-extrabold text-zinc-900 dark:text-white">
          2. Mandatory 8 MCP Tool Contracts
        </h2>
        <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
          All monetary <code className="font-mono">*_paise</code> fields are integer paise (INR × 100). No tool accepts <code className="font-mono">user_id</code>.
        </p>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[600px] text-left text-xs">
            <thead>
              <tr className="border-b border-zinc-200 text-zinc-500 dark:border-zinc-800">
                <th className="py-2 pr-3 font-bold">Tool</th>
                <th className="py-2 pr-3 font-bold">Type</th>
                <th className="py-2 font-bold">Parameters</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100 dark:divide-zinc-800/70">
              {MCP_TOOLS.map((t) => (
                <tr key={t.name}>
                  <td className="py-2.5 pr-3 font-mono font-bold text-brand-600 dark:text-brand-400">
                    {t.name}
                  </td>
                  <td className="py-2.5 pr-3">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        t.mode === 'Read-only'
                          ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                          : t.mode === 'Destructive'
                            ? 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300'
                            : 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300'
                      }`}
                    >
                      {t.mode}
                    </span>
                  </td>
                  <td className="py-2.5 font-mono text-[11px] text-zinc-600 dark:text-zinc-300">
                    {t.params}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Code Snippets & Inspector */}
      <section className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <div className="min-w-0 rounded-3xl border border-zinc-200 bg-white p-5 shadow-card dark:border-zinc-800 dark:bg-[#171A21]">
          <div className="flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-sm font-extrabold">
              <Code2 className="h-4 w-4 text-brand-500" />
              cURL: Obtain Token
            </h3>
            <button
              type="button"
              onClick={() => void copyText('curl', CURL_SNIPPET)}
              className="inline-flex items-center gap-1 rounded-lg bg-zinc-100 px-2.5 py-1 text-[11px] font-bold dark:bg-zinc-800"
            >
              {copiedKey === 'curl' ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
              Copy
            </button>
          </div>
          <pre className="mt-3 overflow-x-auto rounded-2xl bg-zinc-950 p-4 font-mono text-[11px] text-zinc-100">
            {CURL_SNIPPET}
          </pre>

          <h3 className="mt-5 text-sm font-extrabold">MCP Inspector</h3>
          <ol className="mt-2 list-inside list-decimal space-y-1 text-xs text-zinc-600 dark:text-zinc-400">
            <li>Run <code className="rounded bg-zinc-100 px-1 font-mono dark:bg-zinc-800">npx @modelcontextprotocol/inspector</code></li>
            <li>Set Transport to <strong>Streamable HTTP</strong></li>
            <li>Set URL to <code className="font-mono">http://localhost:8000/mcp</code></li>
            <li>Add header <code className="font-mono">Authorization: Bearer &lt;TOKEN&gt;</code></li>
          </ol>
        </div>

        <div className="min-w-0 rounded-3xl border border-zinc-200 bg-white p-5 shadow-card dark:border-zinc-800 dark:bg-[#171A21]">
          <div className="flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-sm font-extrabold">
              <Code2 className="h-4 w-4 text-brand-500" />
              Official Python MCP Client
            </h3>
            <button
              type="button"
              onClick={() => void copyText('py', PYTHON_SNIPPET)}
              className="inline-flex items-center gap-1 rounded-lg bg-zinc-100 px-2.5 py-1 text-[11px] font-bold dark:bg-zinc-800"
            >
              {copiedKey === 'py' ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
              Copy
            </button>
          </div>
          <pre className="mt-3 overflow-x-auto rounded-2xl bg-zinc-950 p-4 font-mono text-[11px] leading-relaxed text-zinc-100">
            {PYTHON_SNIPPET}
          </pre>
        </div>
      </section>

      <section className="flex items-start gap-3 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
        <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-amber-600 dark:text-amber-400" />
        <div>
          <p className="font-bold">Security & Trust Boundary</p>
          <p className="mt-1">
            Server-side <code className="font-mono">confirmation_id</code> and <code className="font-mono">high_value_challenge</code> tokens verify payload integrity and step ordering — external MCP clients are responsible for obtaining explicit human consent before calling <code className="font-mono">place_order</code>. The Genie web app enforces an explicit modal click and never lets the LLM invoke <code className="font-mono">place_order</code> autonomously.
          </p>
        </div>
      </section>
    </div>
  );
};
