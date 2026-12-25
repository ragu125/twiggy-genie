import React, { useState } from 'react';
import { CheckCircle2, ChevronDown, ChevronRight, Wrench, XCircle } from 'lucide-react';
import type { ToolTraceEntry } from '../types/api';

export const ToolActivityList: React.FC<{ traces: ToolTraceEntry[] }> = ({ traces }) => {
  const [expanded, setExpanded] = useState(false);
  if (!traces.length) return null;

  return (
    <div className="mt-2 rounded-xl border border-zinc-200/80 bg-zinc-50/80 p-2 dark:border-zinc-800 dark:bg-zinc-900/50">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        className="flex w-full items-center justify-between gap-2 text-left text-[11px] font-semibold text-zinc-600 hover:text-brand-600 dark:text-zinc-400 dark:hover:text-brand-400"
      >
        <span className="inline-flex items-center gap-1.5">
          <Wrench className="h-3.5 w-3.5 text-brand-500" />
          {traces.length} MCP tool {traces.length === 1 ? 'call' : 'calls'}
          <span className="flex flex-wrap gap-1">
            {traces.map((t, i) => (
              <span
                key={`${t.tool}-${i}`}
                className={`inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                  t.ok
                    ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                    : 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300'
                }`}
              >
                {t.ok ? <CheckCircle2 className="h-2.5 w-2.5" /> : <XCircle className="h-2.5 w-2.5" />}
                {t.tool}
              </span>
            ))}
          </span>
        </span>
        {expanded ? <ChevronDown className="h-3.5 w-3.5 shrink-0" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0" />}
      </button>

      {expanded && (
        <div className="mt-2 space-y-1.5 border-t border-zinc-200 pt-2 dark:border-zinc-800">
          {traces.map((t, i) => (
            <div
              key={`${t.tool}-detail-${i}`}
              className="rounded-lg bg-white p-2 text-[11px] text-zinc-700 dark:bg-zinc-950 dark:text-zinc-300"
            >
              <div className="flex items-center justify-between font-semibold">
                <span className="font-mono text-brand-600 dark:text-brand-400">{t.tool}</span>
                <span className={t.ok ? 'text-emerald-600' : 'text-rose-600'}>
                  {t.ok ? 'OK' : t.error?.code ?? 'ERROR'}
                </span>
              </div>
              <pre className="mt-1 overflow-x-auto whitespace-pre-wrap break-all font-mono text-[10px] text-zinc-500 dark:text-zinc-400">
                args: {JSON.stringify(t.arguments)}
              </pre>
              {t.summary && (
                <pre className="mt-0.5 overflow-x-auto whitespace-pre-wrap break-all font-mono text-[10px] text-emerald-700 dark:text-emerald-400">
                  result: {JSON.stringify(t.summary)}
                </pre>
              )}
              {t.error && (
                <p className="mt-0.5 text-[10px] font-medium text-rose-600 dark:text-rose-400">
                  {t.error.message}
                </p>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
