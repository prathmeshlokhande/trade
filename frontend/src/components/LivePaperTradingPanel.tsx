import type { LiveClosedTrade, LiveOpenTrade, LivePaperSnapshot, TradingMode } from "../types/api";
import { Badge, DataStatusBadge, EmptyState, formatINR, KpiCard, Panel } from "./ui";

function fmtNum(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return v.toFixed(digits);
}

function fmtTsIST(ts: string | null | undefined): string {
  if (!ts) return "—";
  try {
    return new Date(ts).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", hour12: false });
  } catch {
    return ts;
  }
}

function pnlClass(v: number): string {
  return v > 0 ? "text-emerald-400" : v < 0 ? "text-rose-400" : "text-slate-300";
}

export function LivePaperTradingPanel({
  snapshot,
  selectedMode,
  onSelectMode,
  onRefresh,
  compact = false,
}: {
  snapshot: LivePaperSnapshot | null;
  selectedMode: TradingMode;
  onSelectMode?: (m: TradingMode) => void;
  onRefresh?: () => void;
  compact?: boolean;
}) {
  if (!snapshot) {
    return (
      <Panel title="LIVE PAPER TRADING" subtitle="Loading isolated ledger telemetry...">
        <div className="py-4 text-xs text-slate-400">Connecting to backend ledger for {selectedMode}...</div>
      </Panel>
    );
  }

  const s = snapshot.summary;
  const di = snapshot.data_integrity;
  const isResearch = snapshot.mode === "PAPER_RESEARCH";
  const openTrades: LiveOpenTrade[] = snapshot.open_trades ?? [];
  const recentlyClosed: LiveClosedTrade[] = snapshot.recently_closed ?? [];
  const allTrades: LiveClosedTrade[] = snapshot.all_trades ?? [];

  return (
    <div className="space-y-4">
      <Panel
        title="LIVE PAPER TRADING"
        subtitle={
          isResearch
            ? `Isolated PAPER_RESEARCH • Start ${formatINR(s.starting_capital)} • Max Risk: DISABLED • Daily Loss: DISABLED • Trades/Day: UNLIMITED (signal-based) • EOD: 15:15 IST`
            : `Isolated ${snapshot.mode} • Start ${formatINR(s.starting_capital)} • Max Risk: ${snapshot.config.max_risk_per_trade_inr !== null ? formatINR(snapshot.config.max_risk_per_trade_inr) : "DISABLED"} • Daily Loss: ${snapshot.config.max_daily_loss_inr !== null ? formatINR(snapshot.config.max_daily_loss_inr) : "DISABLED"} • Max Trades/Day: ${snapshot.config.max_trades_per_day ?? "UNLIMITED"}`
        }
        right={
          <div className="flex flex-wrap items-center gap-2">
            {onSelectMode && (
              <div className="flex rounded-lg border border-terminal-border bg-terminal-surface p-0.5 text-[11px]">
                {(["PAPER_RESEARCH", "PAPER", "DEMO"] as TradingMode[]).map((m) => (
                  <button
                    key={m}
                    onClick={() => onSelectMode(m)}
                    className={`rounded-md px-2 py-1 font-semibold transition ${
                      selectedMode === m
                        ? "bg-sky-500 text-slate-950"
                        : "text-slate-300 hover:text-white"
                    }`}
                  >
                    {m}
                  </button>
                ))}
              </div>
            )}
            <DataStatusBadge status={di.status} />
            <Badge variant={s.reconciliation_ok ? "good" : "warn"}>
              {s.reconciliation_ok ? "LEDGER RECONCILED" : `DIFF ${formatINR(s.reconciliation_diff)}`}
            </Badge>
            {onRefresh && (
              <button
                onClick={onRefresh}
                className="rounded-md border border-terminal-border bg-terminal-surface px-2 py-1 text-[11px] font-medium text-slate-200 hover:bg-slate-800"
              >
                Refresh
              </button>
            )}
          </div>
        }
      >
        {/* 2. Today's Trade Summary & Live P&L */}
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
          <KpiCard label="Trades Today" value={String(s.trades_today)} sub={`${s.open_positions} open • ${s.closed_positions} closed`} />
          <KpiCard label="Wins / Losses" value={`${s.winning_trades} / ${s.losing_trades}`} sub={`Win Rate: ${s.win_rate_pct !== null ? `${s.win_rate_pct}%` : "N/A"}`} />
          <KpiCard label="Realized Net P&L" value={formatINR(s.realized_pnl)} sub={`Charges: ${formatINR(s.total_charges)}`} tone={s.realized_pnl >= 0 ? "good" : "bad"} />
          <KpiCard
            label="Est. Unrealized P&L"
            value={formatINR(s.unrealized_pnl)}
            sub={`Gross: ${formatINR(s.unrealized_gross_pnl)} • Est. chg: ${formatINR(s.estimated_open_charges)}`}
            tone={s.unrealized_pnl >= 0 ? "info" : "warn"}
          />
          <KpiCard label="Total Net P&L" value={formatINR(s.total_net_pnl)} sub="Realized + est. unrealized" tone={s.total_net_pnl >= 0 ? "good" : "bad"} />
          <KpiCard
            label="Available / Invested"
            value={formatINR(s.available_capital)}
            sub={`Deployed: ${formatINR(s.invested_capital)}`}
            tone="info"
          />
        </div>

        <div className="mt-2.5 grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
          <KpiCard label="Gross Profit" value={formatINR(s.gross_profit)} tone="good" />
          <KpiCard label="Gross Loss" value={formatINR(s.gross_loss)} tone={s.gross_loss > 0 ? "bad" : "default"} />
          <KpiCard label="Gross PF" value={s.gross_profit_factor !== null ? String(s.gross_profit_factor) : "N/A"} sub="Pre-charge" />
          <KpiCard label="Net PF" value={s.net_profit_factor !== null ? String(s.net_profit_factor) : "N/A"} sub="Post-charge" />
          <KpiCard label="Max Drawdown" value={s.max_drawdown_pct !== null ? `${s.max_drawdown_pct}%` : "N/A"} sub={`Mode: ${snapshot.mode}`} />
          <KpiCard label="Current Capital" value={formatINR(s.current_capital)} sub={`Start: ${formatINR(s.starting_capital)}`} tone="info" />
        </div>

        {/* 1. Active / Open Trades (All 20 Fields) */}
        <div className="mt-5">
          <div className="mb-2 flex items-center justify-between gap-2">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-sky-300">
              1. Active / Open Trades ({openTrades.length})
            </h4>
            <span className="text-[10px] text-slate-400">
              Unrealized values are marked ESTIMATED until exited • Updated {fmtTsIST(snapshot.updated_at_utc)}
            </span>
          </div>
          {openTrades.length === 0 ? (
            <EmptyState
              title={`No open positions in ${snapshot.mode}`}
              description="Active CALL/PUT trades appear here immediately during market hours with live premium, trailing stop, deployed capital, estimated charges, and unrealized P&L."
            />
          ) : (
            <div className="overflow-x-auto rounded-lg border border-terminal-border">
              <table className="w-full min-w-[1380px] text-left text-[11px]">
                <thead className="bg-terminal-surface text-terminal-muted">
                  <tr>
                    <th className="px-2.5 py-2">ID / #</th>
                    <th className="px-2.5 py-2">Entry (IST)</th>
                    <th className="px-2.5 py-2">Strategy</th>
                    <th className="px-2.5 py-2">Index</th>
                    <th className="px-2.5 py-2">Type</th>
                    <th className="px-2.5 py-2">Strike</th>
                    <th className="px-2.5 py-2">Expiry</th>
                    <th className="px-2.5 py-2">Lot</th>
                    <th className="px-2.5 py-2">Qty (Lots)</th>
                    <th className="px-2.5 py-2">Entry ₹</th>
                    <th className="px-2.5 py-2">Current ₹</th>
                    <th className="px-2.5 py-2">SL ₹</th>
                    <th className="px-2.5 py-2">Target</th>
                    <th className="px-2.5 py-2">Trailing SL</th>
                    <th className="px-2.5 py-2">Deployed</th>
                    <th className="px-2.5 py-2">Est. Chg</th>
                    <th className="px-2.5 py-2">Unreal. Gross</th>
                    <th className="px-2.5 py-2">Est. Net P&L</th>
                    <th className="px-2.5 py-2">Status</th>
                    <th className="px-2.5 py-2">Source</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-terminal-border/60">
                  {openTrades.map((t) => (
                    <tr key={t.id} className="hover:bg-slate-800/40">
                      <td className="px-2.5 py-2 font-mono font-semibold text-slate-100">#{t.trade_number} (ID {t.id})</td>
                      <td className="px-2.5 py-2 whitespace-nowrap text-slate-300">{fmtTsIST(t.entry_ts)}</td>
                      <td className="px-2.5 py-2 font-mono text-sky-300">{t.strategy_code}</td>
                      <td className="px-2.5 py-2 font-semibold">{t.symbol}</td>
                      <td className="px-2.5 py-2"><Badge variant={t.option_type === "CE" ? "good" : "bad"}>{t.option_type}</Badge></td>
                      <td className="px-2.5 py-2 tabular-nums">{t.strike.toFixed(0)}</td>
                      <td className="px-2.5 py-2 whitespace-nowrap text-slate-300">{t.expiry_date}</td>
                      <td className="px-2.5 py-2 tabular-nums">{t.lot_size}</td>
                      <td className="px-2.5 py-2 tabular-nums whitespace-nowrap">{t.quantity} ({t.lots})</td>
                      <td className="px-2.5 py-2 tabular-nums">{fmtNum(t.entry_price)}</td>
                      <td className="px-2.5 py-2 tabular-nums font-semibold text-slate-100">{fmtNum(t.current_price)}</td>
                      <td className="px-2.5 py-2 tabular-nums text-amber-300">{fmtNum(t.stop_loss)}</td>
                      <td className="px-2.5 py-2 whitespace-nowrap text-slate-300">{t.target_price !== null ? `₹${fmtNum(t.target_price)}` : "Dynamic"}</td>
                      <td className="px-2.5 py-2 tabular-nums text-sky-300">{fmtNum(t.trailing_stop)}</td>
                      <td className="px-2.5 py-2 tabular-nums">{formatINR(t.deployed_capital)}</td>
                      <td className="px-2.5 py-2 tabular-nums text-slate-300">{formatINR(t.estimated_charges)}</td>
                      <td className={`px-2.5 py-2 tabular-nums font-medium ${pnlClass(t.unrealized_gross_pnl)}`}>{formatINR(t.unrealized_gross_pnl)}</td>
                      <td className={`px-2.5 py-2 tabular-nums font-semibold ${pnlClass(t.estimated_net_pnl)}`}>{formatINR(t.estimated_net_pnl)}</td>
                      <td className="px-2.5 py-2"><Badge variant="paper">{t.status}</Badge></td>
                      <td className="px-2.5 py-2"><DataStatusBadge status={t.data_source} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* 3. Recently Closed Trades */}
        <div className="mt-5">
          <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
            3. Recently Closed Trades ({recentlyClosed.length})
          </h4>
          {recentlyClosed.length === 0 ? (
            <div className="rounded-lg border border-terminal-border/70 bg-terminal-surface/50 px-3 py-3 text-xs text-slate-400">
              No closed trades recorded in {snapshot.mode} yet.
            </div>
          ) : (
            <ClosedTradesTable trades={recentlyClosed} />
          )}
        </div>

        {/* 4. Complete Trade History */}
        {!compact && (
          <div className="mt-5">
            <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
              4. Complete Trade History ({allTrades.length})
            </h4>
            {allTrades.length === 0 ? (
              <div className="rounded-lg border border-terminal-border/70 bg-terminal-surface/50 px-3 py-3 text-xs text-slate-400">
                Complete {snapshot.mode} history is empty.
              </div>
            ) : (
              <ClosedTradesTable trades={allTrades} />
            )}
          </div>
        )}
      </Panel>
    </div>
  );
}

export function ClosedTradesTable({ trades }: { trades: LiveClosedTrade[] }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-terminal-border">
      <table className="w-full min-w-[980px] text-left text-[11px]">
        <thead className="bg-terminal-surface text-terminal-muted">
          <tr>
            <th className="px-2.5 py-2">#</th>
            <th className="px-2.5 py-2">Contract</th>
            <th className="px-2.5 py-2">Strategy</th>
            <th className="px-2.5 py-2">Qty</th>
            <th className="px-2.5 py-2">Entry ₹</th>
            <th className="px-2.5 py-2">Exit ₹</th>
            <th className="px-2.5 py-2">Gross P&L</th>
            <th className="px-2.5 py-2">Charges</th>
            <th className="px-2.5 py-2">Net P&L</th>
            <th className="px-2.5 py-2">Exit Reason</th>
            <th className="px-2.5 py-2">Source</th>
            <th className="px-2.5 py-2">Exit (IST)</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-terminal-border/60">
          {trades.map((t) => (
            <tr key={t.id} className="hover:bg-slate-800/40">
              <td className="px-2.5 py-2 font-mono text-slate-400">#{t.trade_number}</td>
              <td className="px-2.5 py-2 font-medium whitespace-nowrap text-slate-100">{t.trading_symbol}</td>
              <td className="px-2.5 py-2 font-mono text-sky-300">{t.strategy_code}</td>
              <td className="px-2.5 py-2 tabular-nums">{t.quantity}</td>
              <td className="px-2.5 py-2 tabular-nums">{fmtNum(t.entry_price)}</td>
              <td className="px-2.5 py-2 tabular-nums">{fmtNum(t.exit_price)}</td>
              <td className={`px-2.5 py-2 tabular-nums ${pnlClass(t.gross_pnl)}`}>{formatINR(t.gross_pnl)}</td>
              <td className="px-2.5 py-2 tabular-nums text-slate-300">{formatINR(t.total_charges)}</td>
              <td className={`px-2.5 py-2 tabular-nums font-semibold ${pnlClass(t.net_pnl)}`}>{formatINR(t.net_pnl)}</td>
              <td className="px-2.5 py-2 text-slate-300">{t.exit_reason}</td>
              <td className="px-2.5 py-2"><Badge variant={t.verification_status.includes("UPSTOX") ? "good" : "simulated"}>{t.verification_status}</Badge></td>
              <td className="px-2.5 py-2 whitespace-nowrap text-slate-400">{fmtTsIST(t.exit_ts)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
