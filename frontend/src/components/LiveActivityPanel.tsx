import { useEffect, useState } from "react";
import { safeFetchJson } from "../lib/api";
import type { TradingMode } from "../types/api";
import { Badge, KpiCard, Panel } from "./ui";

interface ActivityPayload {
  mode: string;
  date_ist: string;
  rest_fallback_active: boolean;
  last_rest_fallback_ist: string | null;
  ws_last_error: string | null;
  ws_reconnect_attempts: number;
  market_status: {
    nse: { status: string; is_open: boolean };
    bse: { status: string; is_open: boolean };
  };
  feed_status?: {
    index_feed: { status: string; provider: string; ws_connected: boolean; ws_state: string; last_exchange_timestamp: string | null; data_age_seconds: number | null };
    option_feed: { status: string; provider: string; active_subscriptions: number; last_option_tick_timestamp: string | null; data_age_seconds: number | null };
  };
  daily_signal_stats: { detected: number; accepted: number; rejected: number };
  evaluations: Array<{
    timestamp_ist: string;
    symbol: string;
    strategy_code: string;
    ema50_trend: string;
    ema50: number | null;
    close: number | null;
    pullback: boolean;
    engulfing: boolean;
    direction: string;
    signal_generated: boolean;
    validation_result: string;
    rejection_reason: string;
  }>;
  pipeline_events: Array<{
    timestamp_ist: string;
    stage: string;
    mode: string;
    symbol: string;
    contract: string;
    strategy_code: string;
    reason: string;
  }>;
}

function fmtIstTime(ts: string | null | undefined): string {
  if (!ts) return "—";
  try {
    return new Date(ts).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour12: false });
  } catch {
    return ts;
  }
}

export function LiveActivityPanel({ selectedMode }: { selectedMode: TradingMode }) {
  const [data, setData] = useState<ActivityPayload | null>(null);

  useEffect(() => {
    let active = true;
    const load = () => {
      safeFetchJson<ActivityPayload>(`/api/v1/trading/activity?mode=${encodeURIComponent(selectedMode)}`)
        .then((res) => { if (active) setData(res); })
        .catch(() => {});
    };
    load();
    const timer = window.setInterval(load, 5000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [selectedMode]);

  if (!data) {
    return (
      <Panel title="Live Market & Trading Activity Pipeline" subtitle="Loading evaluations, signal pipeline & feed health...">
        <div className="py-3 text-xs text-slate-400">Connecting to /api/v1/trading/activity...</div>
      </Panel>
    );
  }

  const idx = data.feed_status?.index_feed;
  const opt = data.feed_status?.option_feed;
  const st = data.daily_signal_stats;
  const feedModeBadge = idx?.ws_connected
    ? "WEBSOCKET_LIVE"
    : data.rest_fallback_active
      ? "REST_FALLBACK"
      : "DISCONNECTED";

  return (
    <Panel
      title="Live Market & Trading Activity Pipeline"
      subtitle={`NSE: ${data.market_status.nse.status} • BSE: ${data.market_status.bse.status} • Complete visibility into every evaluation, rejection & stage transition`}
      right={
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant={feedModeBadge === "WEBSOCKET_LIVE" ? "good" : feedModeBadge === "REST_FALLBACK" ? "warn" : "bad"}>
            {feedModeBadge}
          </Badge>
          <Badge variant={idx?.status === "VERIFIED LIVE" ? "good" : idx?.status === "DELAYED" ? "paper" : "bad"}>
            INDEX: {idx?.status ?? "UNKNOWN"}
          </Badge>
          <Badge variant={opt?.status === "VERIFIED LIVE" ? "good" : opt?.status === "IDLE" ? "neutral" : "warn"}>
            OPTION: {opt?.status ?? "IDLE"}
          </Badge>
        </div>
      }
    >
      {data.ws_last_error && (
        <div className="mb-3 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
          <b>Upstox V3 WS Error (Reconnects: {data.ws_reconnect_attempts}):</b> {data.ws_last_error}
          {data.rest_fallback_active && (
            <span className="ml-2 text-emerald-300">
              • REST_FALLBACK active (last refresh {fmtIstTime(data.last_rest_fallback_ist)} IST)
            </span>
          )}
        </div>
      )}

      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <KpiCard label="Signals Detected Today" value={String(st.detected)} sub={`Date: ${data.date_ist}`} tone="info" />
        <KpiCard label="Signals Accepted" value={String(st.accepted)} sub="Validated for entry" tone={st.accepted > 0 ? "good" : "default"} />
        <KpiCard label="Signals Rejected" value={String(st.rejected)} sub="Zero silent drops" tone={st.rejected > 0 ? "warn" : "default"} />
        <KpiCard label="WS Reconnects" value={String(data.ws_reconnect_attempts)} sub={`Active Opt Subs: ${opt?.active_subscriptions ?? 0}`} />
      </div>

      {/* Strategy Evaluations */}
      <div className="mt-4">
        <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-sky-300">
          Strategy Activity — EMA50_ENGULFING ({data.evaluations.length})
        </h4>
        {data.evaluations.length === 0 ? (
          <div className="rounded-lg border border-terminal-border/70 bg-terminal-surface/50 px-3 py-2.5 text-xs text-slate-400">
            No live evaluations recorded in current session buffer yet (runs automatically Mon–Fri 09:15–15:15 IST).
          </div>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-terminal-border">
            <table className="w-full min-w-[780px] text-left text-[11px]">
              <thead className="bg-terminal-surface text-terminal-muted">
                <tr>
                  <th className="px-2.5 py-1.5">Time (IST)</th>
                  <th className="px-2.5 py-1.5">Index</th>
                  <th className="px-2.5 py-1.5">EMA50 Trend</th>
                  <th className="px-2.5 py-1.5">Pullback</th>
                  <th className="px-2.5 py-1.5">Engulfing</th>
                  <th className="px-2.5 py-1.5">Dir</th>
                  <th className="px-2.5 py-1.5">Result</th>
                  <th className="px-2.5 py-1.5">Reason</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-terminal-border/60">
                {data.evaluations.slice(0, 20).map((e, i) => (
                  <tr key={`${e.timestamp_ist}-${e.symbol}-${i}`}>
                    <td className="px-2.5 py-1.5 whitespace-nowrap text-slate-300">{fmtIstTime(e.timestamp_ist)}</td>
                    <td className="px-2.5 py-1.5 font-semibold">{e.symbol}</td>
                    <td className="px-2.5 py-1.5 text-slate-300">{e.ema50_trend}</td>
                    <td className="px-2.5 py-1.5">{e.pullback ? <Badge variant="good">YES</Badge> : "NO"}</td>
                    <td className="px-2.5 py-1.5">{e.engulfing ? <Badge variant="good">YES</Badge> : "NO"}</td>
                    <td className="px-2.5 py-1.5 font-mono">{e.direction}</td>
                    <td className="px-2.5 py-1.5">
                      <Badge variant={e.validation_result === "ACCEPTED" ? "good" : e.validation_result === "REJECTED" ? "bad" : "neutral"}>
                        {e.validation_result}
                      </Badge>
                    </td>
                    <td className="px-2.5 py-1.5 text-slate-400">{e.rejection_reason || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Trade Pipeline Timeline */}
      <div className="mt-4">
        <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
          Trade Pipeline Timeline ({data.pipeline_events.length})
        </h4>
        {data.pipeline_events.length === 0 ? (
          <div className="rounded-lg border border-terminal-border/70 bg-terminal-surface/50 px-3 py-2.5 text-xs text-slate-400">
            Waiting for next SIGNAL_DETECTED event during market hours.
          </div>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-terminal-border">
            <table className="w-full min-w-[680px] text-left text-[11px]">
              <thead className="bg-terminal-surface text-terminal-muted">
                <tr>
                  <th className="px-2.5 py-1.5">Time (IST)</th>
                  <th className="px-2.5 py-1.5">Stage</th>
                  <th className="px-2.5 py-1.5">Mode</th>
                  <th className="px-2.5 py-1.5">Contract</th>
                  <th className="px-2.5 py-1.5">Reason / Detail</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-terminal-border/60">
                {data.pipeline_events.slice(0, 25).map((ev, i) => (
                  <tr key={`${ev.timestamp_ist}-${ev.stage}-${i}`}>
                    <td className="px-2.5 py-1.5 whitespace-nowrap text-slate-300">{fmtIstTime(ev.timestamp_ist)}</td>
                    <td className="px-2.5 py-1.5">
                      <Badge
                        variant={
                          ev.stage === "SIGNAL_REJECTED"
                            ? "bad"
                            : ev.stage === "OPEN" || ev.stage === "PAPER_ENTRY_CREATED" || ev.stage === "SIGNAL_VALIDATED"
                              ? "good"
                              : ev.stage === "CLOSED"
                                ? "paper"
                                : "neutral"
                        }
                      >
                        {ev.stage}
                      </Badge>
                    </td>
                    <td className="px-2.5 py-1.5 font-mono text-[10px] text-slate-400">{ev.mode}</td>
                    <td className="px-2.5 py-1.5 font-medium whitespace-nowrap">{ev.contract}</td>
                    <td className="px-2.5 py-1.5 text-slate-300">{ev.reason || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </Panel>
  );
}
