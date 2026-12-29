import { useEffect, useState } from "react";
import { api, safeFetchJson } from "../lib/api";
import type {
  AuditLogItem,
  BackupListResponse,
  BrokerItem,
  CapitalLedgerResponse,
  NotificationItem,
  PerformanceBucket,
  RiskConfig,
  SystemLogItem,
} from "../types/api";
import { Badge, EmptyState, formatINR, KpiCard, Panel } from "../components/ui";

export function RiskManagementScreen({ onUpdated }: { onUpdated: () => void }) {
  const [config, setConfig] = useState<RiskConfig | null>(null);
  const [reason, setReason] = useState("Manual operator emergency halt");
  const [msg, setMsg] = useState("");
  const [events, setEvents] = useState<Array<Record<string, unknown>>>([]);
  const [calcEntry, setCalcEntry] = useState("100");
  const [calcSl, setCalcSl] = useState("94");
  const [calcTp, setCalcTp] = useState("118");
  const [calcLot, setCalcLot] = useState("25");
  const [calcResult, setCalcResult] = useState<{ sizing: Record<string, unknown>; one_lot_sl_charges: Record<string, number> } | null>(null);

  const runCalc = async () => {
    if (!config) return;
    const res = await api.calculateRiskPreview({
      entry_price: Number(calcEntry),
      stop_loss_price: Number(calcSl),
      target_price: Number(calcTp),
      lot_size: Number(calcLot),
      available_capital: config.initial_capital_inr,
      max_risk_inr: config.max_risk_per_trade_inr ?? 250,
      exchange: "NSE",
      half_spread_points: 0.25,
    });
    setCalcResult(res);
  };

  const load = () => {
    api.getRiskConfig().then(setConfig).catch(() => {});
    api.getRiskEvents().then((r) => setEvents(r.items)).catch(() => {});
  };
  useEffect(load, []);

  const save = async () => {
    if (!config) return;
    setMsg("");
    try {
      const updated = await api.updateRiskConfig({
        max_risk_per_trade_inr: Number(config.max_risk_per_trade_inr),
        max_daily_loss_inr: Number(config.max_daily_loss_inr),
        max_trades_per_day: Number(config.max_trades_per_day),
        min_risk_reward_ratio: Number(config.min_risk_reward_ratio),
        max_simultaneous_positions: Number(config.max_simultaneous_positions),
        intraday_squareoff_time_ist: config.intraday_squareoff_time_ist,
      });
      setConfig(updated);
      setMsg("Risk configuration saved and audited.");
      onUpdated();
      load();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Failed to save risk config.");
    }
  };

  const toggleKill = async (activate: boolean) => {
    setMsg("");
    try {
      if (activate) {
        await api.activateKillSwitch(reason);
        setMsg("Emergency Kill Switch ACTIVATED. All entries halted.");
      } else {
        await api.resetKillSwitch(reason);
        setMsg("Emergency Kill Switch cleared. System remains in PAPER mode.");
      }
      load();
      onUpdated();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Action failed.");
    }
  };

  if (!config) return <Panel title="Risk Management">Loading risk policy...</Panel>;

  return (
    <div className="space-y-4">
      <Panel title="Emergency Kill Switch" subtitle="Immediately halts all new trade entries and writes a critical audit event">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
          <input
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Reason for kill switch action"
            className="flex-1 rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2 text-xs text-slate-100"
          />
          {!config.kill_switch_active ? (
            <button onClick={() => toggleKill(true)} className="rounded-lg bg-rose-600 px-4 py-2 text-xs font-bold text-white hover:bg-rose-500">
              ACTIVATE KILL SWITCH
            </button>
          ) : (
            <button onClick={() => toggleKill(false)} className="rounded-lg bg-emerald-600 px-4 py-2 text-xs font-bold text-white hover:bg-emerald-500">
              RESET KILL SWITCH
            </button>
          )}
        </div>
        <div className="mt-2 text-xs">
          Current State: <Badge variant={config.kill_switch_active ? "bad" : "good"}>{config.kill_switch_active ? "HALTED" : "ARMED / CLEAR"}</Badge>
          {config.kill_switch_reason && <span className="ml-2 text-rose-300">Reason: {config.kill_switch_reason}</span>}
        </div>
      </Panel>

      <Panel title="Risk Budget & Limits (INR)" subtitle="Minimum 1 lot exceeding max risk per trade returns NO TRADE — SL is never narrowed">
        {msg && <div className="mb-3 rounded-lg border border-sky-500/35 bg-sky-500/10 px-3 py-2 text-xs text-sky-200">{msg}</div>}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 text-xs">
          <label className="space-y-1">
            <span className="text-terminal-muted">Max Planned Risk / Trade (INR)</span>
            <input type="number" value={config.max_risk_per_trade_inr ?? 250} onChange={(e) => setConfig({ ...config, max_risk_per_trade_inr: Number(e.target.value) })} className="w-full rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2 text-slate-100" />
          </label>
          <label className="space-y-1">
            <span className="text-terminal-muted">Max Planned Daily Loss (INR)</span>
            <input type="number" value={config.max_daily_loss_inr ?? 500} onChange={(e) => setConfig({ ...config, max_daily_loss_inr: Number(e.target.value) })} className="w-full rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2 text-slate-100" />
          </label>
          <label className="space-y-1">
            <span className="text-terminal-muted">Max Trades / Day</span>
            <input type="number" value={config.max_trades_per_day ?? 2} onChange={(e) => setConfig({ ...config, max_trades_per_day: Number(e.target.value) })} className="w-full rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2 text-slate-100" />
          </label>
          <label className="space-y-1">
            <span className="text-terminal-muted">Minimum Net Risk-Reward Ratio</span>
            <input type="number" step="0.1" value={config.min_risk_reward_ratio} onChange={(e) => setConfig({ ...config, min_risk_reward_ratio: Number(e.target.value) })} className="w-full rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2 text-slate-100" />
          </label>
          <label className="space-y-1">
            <span className="text-terminal-muted">Max Simultaneous Positions</span>
            <input type="number" value={config.max_simultaneous_positions} onChange={(e) => setConfig({ ...config, max_simultaneous_positions: Number(e.target.value) })} className="w-full rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2 text-slate-100" />
          </label>
          <label className="space-y-1">
            <span className="text-terminal-muted">Intraday Square-off Time (IST)</span>
            <input type="text" value={config.intraday_squareoff_time_ist} onChange={(e) => setConfig({ ...config, intraday_squareoff_time_ist: e.target.value })} className="w-full rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2 text-slate-100" />
          </label>
        </div>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap gap-2">
            <Badge variant="good">Options Buying Only</Badge>
            <Badge variant="good">No Overnight</Badge>
            <Badge variant="good">No Martingale</Badge>
            <Badge variant="good">No Averaging Down</Badge>
          </div>
          <button onClick={save} className="rounded-lg bg-sky-500 px-4 py-2 text-xs font-semibold text-slate-950 hover:bg-sky-400">
            Save Risk Configuration
          </button>
        </div>
      </Panel>

      <Panel title="Statutory Cost & Lot-Budget Calculator" subtitle="Live check using NSE/BSE options round-trip brokerage, STT, GST, stamp duty, spread & slippage">
        <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-5">
          <input type="number" value={calcEntry} onChange={(e) => setCalcEntry(e.target.value)} placeholder="Entry" className="rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2" />
          <input type="number" value={calcSl} onChange={(e) => setCalcSl(e.target.value)} placeholder="Stop Loss" className="rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2" />
          <input type="number" value={calcTp} onChange={(e) => setCalcTp(e.target.value)} placeholder="Target" className="rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2" />
          <input type="number" value={calcLot} onChange={(e) => setCalcLot(e.target.value)} placeholder="Lot Size" className="rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2" />
          <button onClick={runCalc} className="rounded-lg bg-sky-500 px-3 py-2 font-semibold text-slate-950 hover:bg-sky-400">Evaluate Setup</button>
        </div>
        {calcResult && (
          <div className="mt-3 rounded-lg border border-terminal-border bg-terminal-surface p-3 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={calcResult.sizing.decision === "APPROVED" ? "good" : "bad"}>{String(calcResult.sizing.decision)}</Badge>
              <span className="text-slate-200">{String(calcResult.sizing.reason)}</span>
            </div>
            <div className="mt-2 grid grid-cols-2 gap-2 text-[11px] text-slate-300 sm:grid-cols-4">
              <div>Brokerage: {formatINR(calcResult.one_lot_sl_charges.brokerage)}</div>
              <div>STT + Stamp: {formatINR(calcResult.one_lot_sl_charges.stt + calcResult.one_lot_sl_charges.stamp_duty)}</div>
              <div>Exch + GST + SEBI: {formatINR(calcResult.one_lot_sl_charges.exchange_txn + calcResult.one_lot_sl_charges.gst + calcResult.one_lot_sl_charges.sebi_fee)}</div>
              <div>All-in Cost (1 lot): <span className="font-semibold text-amber-300">{formatINR(calcResult.one_lot_sl_charges.total_all_in_cost)}</span></div>
            </div>
          </div>
        )}
      </Panel>

      <Panel title="Recent Risk Events">
        {events.length === 0 ? (
          <EmptyState title="No risk events recorded" description="Breaches, blocked live attempts, and kill-switch activations appear here." />
        ) : (
          <div className="space-y-2 text-xs">
            {events.map((ev) => (
              <div key={String(ev.id)} className="rounded-lg border border-terminal-border bg-terminal-surface p-2.5">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-slate-100">{String(ev.event_type)}</span>
                  <Badge variant={ev.severity === "CRITICAL" ? "bad" : "warn"}>{String(ev.severity)}</Badge>
                </div>
                <div className="mt-1 text-slate-300">{String(ev.message)}</div>
              </div>
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}

export function AnalyticsScreen() {
  const [data, setData] = useState<{ buckets: Record<string, PerformanceBucket>; disclaimer: string } | null>(null);
  const [bucket, setBucket] = useState<"VERIFIED" | "SIMULATED" | "UNVERIFIED">("SIMULATED");

  useEffect(() => { api.getPerformance().then(setData).catch(() => {}); }, []);
  const m = data?.buckets[bucket];

  return (
    <div className="space-y-4">
      <Panel
        title="Performance Analytics"
        subtitle={data?.disclaimer || "Clearly separated into VERIFIED, SIMULATED, and UNVERIFIED results"}
        right={
          <div className="flex gap-2">
            {(["VERIFIED", "SIMULATED", "UNVERIFIED"] as const).map((b) => (
              <button key={b} onClick={() => setBucket(b)} className={`rounded-md px-2.5 py-1 text-xs font-medium ${bucket === b ? "bg-sky-500 text-slate-950" : "border border-terminal-border bg-terminal-surface text-slate-300"}`}>
                {b}
              </button>
            ))}
          </div>
        }
      >
        {m ? (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <KpiCard label="Total Trades" value={String(m.total_trades)} />
            <KpiCard label="Win Rate" value={m.win_rate_pct !== null ? `${m.win_rate_pct}%` : "N/A"} />
            <KpiCard label="Net P&L" value={formatINR(m.net_pnl)} />
            <KpiCard label="Total Charges" value={formatINR(m.total_charges)} />
            <KpiCard label="Profit Factor (Net)" value={m.profit_factor !== null ? String(m.profit_factor) : "N/A"} sub={`Gross PF: ${String((m as unknown as Record<string, unknown>).gross_profit_factor ?? "N/A")}`} />
            <KpiCard label="Max Drawdown" value={m.max_drawdown_pct !== null ? `${m.max_drawdown_pct}%` : "N/A"} />
            <KpiCard label="Sharpe / Sortino" value={`${m.sharpe_ratio ?? "N/A"} / ${m.sortino_ratio ?? "N/A"}`} />
            <KpiCard label="Expectancy / Trade" value={m.expected_value_per_trade !== null ? formatINR(m.expected_value_per_trade) : "N/A"} />
          </div>
        ) : (
          <EmptyState title="Loading analytics..." description="Fetching performance buckets." />
        )}
      </Panel>
    </div>
  );
}

export function CapitalManagementScreen({ onUpdated }: { onUpdated: () => void }) {
  const [ledger, setLedger] = useState<CapitalLedgerResponse | null>(null);
  const [modeFilter, setModeFilter] = useState<"ALL" | "PAPER" | "PAPER_RESEARCH" | "DEMO">("ALL");
  const [entryType, setEntryType] = useState<"DEPOSIT" | "WITHDRAWAL">("DEPOSIT");
  const [amount, setAmount] = useState("1000");
  const [description, setDescription] = useState("Virtual paper capital adjustment");
  const [msg, setMsg] = useState("");

  const load = () => { api.getCapitalLedger().then(setLedger).catch(() => {}); };
  useEffect(load, []);

  const visibleItems = (ledger?.items ?? []).filter((r) => modeFilter === "ALL" || r.mode === modeFilter);

  const submit = async () => {
    setMsg("");
    try {
      const res = await api.addCapitalEntry(entryType, Number(amount), description);
      setMsg(`Recorded ${res.reference_id}. New virtual balance: ${formatINR(res.balance_after)}`);
      load();
      onUpdated();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Failed to add ledger entry.");
    }
  };

  return (
    <div className="space-y-4">
      {ledger && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <KpiCard label="Starting Capital" value={formatINR(ledger.summary.starting_capital)} />
          <KpiCard label="Current Capital" value={formatINR(ledger.summary.current_capital)} tone="info" />
          <KpiCard label="Trading Charges" value={formatINR(ledger.summary.trading_charges)} />
          <KpiCard label="Withdrawals" value={formatINR(ledger.summary.withdrawals)} />
        </div>
      )}
      <Panel title="Record Virtual Capital Entry (PAPER Mode)" subtitle="Live risk limits never auto-scale without explicit user approval">
        {msg && <div className="mb-3 rounded-lg border border-sky-500/35 bg-sky-500/10 px-3 py-2 text-xs text-sky-200">{msg}</div>}
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-4 text-xs">
          <select value={entryType} onChange={(e) => setEntryType(e.target.value as "DEPOSIT" | "WITHDRAWAL")} className="rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2">
            <option value="DEPOSIT">DEPOSIT</option>
            <option value="WITHDRAWAL">WITHDRAWAL</option>
          </select>
          <input type="number" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="Amount (INR)" className="rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2" />
          <input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Description" className="rounded-lg border border-terminal-border bg-terminal-surface px-3 py-2" />
          <button onClick={submit} className="rounded-lg bg-sky-500 px-3 py-2 font-semibold text-slate-950 hover:bg-sky-400">Record Entry</button>
        </div>
      </Panel>
      <Panel
        title="Capital Ledger History"
        subtitle="Summary KPIs above reflect the isolated PAPER ledger only. Filter below to inspect PAPER_RESEARCH or DEMO ledgers."
        right={
          <div className="flex flex-wrap gap-1.5">
            {(["ALL", "PAPER", "PAPER_RESEARCH", "DEMO"] as const).map((mf) => (
              <button
                key={mf}
                onClick={() => setModeFilter(mf)}
                className={`rounded-md px-2 py-1 text-[11px] font-medium ${modeFilter === mf ? "bg-sky-500 text-slate-950" : "border border-terminal-border bg-terminal-surface text-slate-300"}`}
              >
                {mf}
              </button>
            ))}
          </div>
        }
      >
        <div className="overflow-x-auto">
          <table className="w-full min-w-[680px] text-left text-xs">
            <thead className="border-b border-terminal-border text-terminal-muted">
              <tr>
                <th className="py-2 pr-3">Ref</th>
                <th className="py-2 pr-3">Mode</th>
                <th className="py-2 pr-3">Type</th>
                <th className="py-2 pr-3">Amount</th>
                <th className="py-2 pr-3">Balance After</th>
                <th className="py-2 pr-3">Status</th>
                <th className="py-2">Description</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60">
              {visibleItems.map((r) => (
                <tr key={r.id}>
                  <td className="py-2 pr-3 font-mono text-[11px]">{r.reference_id}</td>
                  <td className="py-2 pr-3"><Badge variant={r.mode === "PAPER_RESEARCH" ? "simulated" : r.mode === "DEMO" ? "paper" : "neutral"}>{r.mode}</Badge></td>
                  <td className="py-2 pr-3"><Badge>{r.entry_type}</Badge></td>
                  <td className={`py-2 pr-3 tabular-nums ${r.amount >= 0 ? "text-emerald-400" : "text-rose-400"}`}>{formatINR(r.amount)}</td>
                  <td className="py-2 pr-3 tabular-nums font-medium">{formatINR(r.balance_after)}</td>
                  <td className="py-2 pr-3"><Badge variant="simulated">{r.verification_status}</Badge></td>
                  <td className="py-2 text-slate-300">{r.description}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}

export function BrokersScreen() {
  const [brokers, setBrokers] = useState<BrokerItem[]>([]);
  const [providers, setProviders] = useState<Array<Record<string, unknown>>>([]);
  const [diag, setDiag] = useState<Record<string, unknown> | null>(null);
  const [note, setNote] = useState("");

  const load = () => {
    api.getBrokers().then((r) => { setBrokers(r.items); setNote(r.security_note); }).catch(() => {});
    safeFetchJson<{ items?: Array<Record<string, unknown>> }>("/api/v1/engines/providers").then((d) => setProviders(d.items ?? [])).catch(() => {});
    safeFetchJson<Record<string, unknown>>("/api/v1/m11-m12/diagnostics").then(setDiag).catch(() => {});
  };
  useEffect(load, []);

  const toggle = async (b: BrokerItem) => {
    await api.toggleBroker(b.broker_code, !b.is_enabled);
    load();
  };

  return (
    <div className="space-y-4">
      {diag && (
        <Panel title="Live Market Data Diagnostics" subtitle={`TZ: ${String(diag.timezone)} • Freshness limit: ${String(diag.freshness_threshold_seconds)}s • Source: ${String(diag.active_data_source)}`}>
          <div className="text-xs text-slate-300">{String(diag.fallback_policy)}</div>
        </Panel>
      )}
      <Panel title="Data Provider Comparison (Official Public Docs)" subtitle="Prefers authorized free tiers (Angel One SmartAPI / Upstox) — never silently falls back to SIMULATED data">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[780px] text-left text-xs">
            <thead className="border-b border-terminal-border text-terminal-muted">
              <tr>
                <th className="py-2 pr-3">Provider</th>
                <th className="py-2 pr-3">Pricing</th>
                <th className="py-2 pr-3">Auth</th>
                <th className="py-2 pr-3">Rate Limit</th>
                <th className="py-2 pr-3">OC / Greeks</th>
                <th className="py-2">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60">
              {providers.map((p) => (
                <tr key={String(p.code)}>
                  <td className="py-2 pr-3 font-semibold text-slate-100">
                    {String(p.name)}
                    {Boolean(p.recommended_free_tier) && <span className="ml-1.5 text-[10px] text-emerald-400">FREE</span>}
                  </td>
                  <td className="py-2 pr-3 text-slate-300">{String(p.pricing)}</td>
                  <td className="py-2 pr-3 text-slate-400">{String(p.auth_method)}</td>
                  <td className="py-2 pr-3 text-slate-400">{String(p.rate_limit_summary)}</td>
                  <td className="py-2 pr-3">
                    {p.supports_native_option_chain ? "OC" : "WS-build"} / {p.supports_native_greeks ? "Greeks" : "BS-local"}
                  </td>
                  <td className="py-2"><Badge variant={String(p.connection_status).includes("SIMULATED") ? "simulated" : "warn"}>{String(p.connection_status)}</Badge></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <Panel title="Broker Configuration & Data Adapters" subtitle={note || "Server-side env secrets only"}>
        <div className="space-y-3">
          {brokers.map((b) => (
            <div key={b.broker_code} className="rounded-xl border border-terminal-border bg-terminal-surface p-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="text-sm font-semibold text-slate-100">{b.display_name}</div>
                  <div className="mt-0.5 text-[11px] text-terminal-muted">{b.compliance_notes}</div>
                </div>
                <div className="flex items-center gap-2">
                  <Badge variant={b.credentials_configured ? "good" : "warn"}>
                    {b.credentials_configured ? "ENV KEYS SET" : "KEYS NOT SET"}
                  </Badge>
                  <Badge>{b.connection_status}</Badge>
                  <button onClick={() => toggle(b)} className="rounded-md border border-terminal-border bg-terminal-card px-2.5 py-1 font-semibold hover:bg-slate-800">
                    {b.is_enabled ? "Disable" : "Enable"}
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      </Panel>
    </div>
  );
}

export function NotificationsScreen() {
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [tg, setTg] = useState<{ status: string; bot_token_masked: string; enabled: boolean } | null>(null);
  const [msg, setMsg] = useState("");
  const [browserPerm, setBrowserPerm] = useState<string>(
    typeof window !== "undefined" && "Notification" in window ? Notification.permission : "unsupported",
  );

  const load = () => {
    api.getNotifications().then((r) => { setItems(r.items); setTg(r.telegram); }).catch(() => {});
  };
  useEffect(load, []);

  const enableBrowserAlerts = async () => {
    if (!("Notification" in window)) return;
    const perm = await Notification.requestPermission();
    setBrowserPerm(perm);
    if (perm === "granted") {
      new Notification("AI ALGO TRADING PRO", { body: "Browser BUY/SELL trade alerts enabled!" });
    }
  };

  const sendTest = async () => {
    setMsg("");
    try {
      const res = await api.sendTestNotification();
      setMsg(
        res.telegram.sent
          ? "Test alert sent to BOTH Dashboard and Telegram!"
          : `Dashboard alert recorded. Telegram status: ${res.telegram.status ?? "NOT_CONFIGURED"}.`,
      );
      load();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Failed to send test alert.");
    }
  };

  return (
    <div className="space-y-4">
      <Panel
        title="BUY / SELL Trade Alerts (Dashboard + Browser + Telegram)"
        subtitle="Automatic alerts fire on every PAPER_RESEARCH trade entry (BUY) and exit (SELL) with price, SL, charges & net P&L"
        right={
          <div className="flex flex-wrap gap-2">
            {browserPerm !== "unsupported" && (
              <button
                onClick={enableBrowserAlerts}
                className="rounded-md border border-terminal-border bg-terminal-surface px-3 py-1.5 text-xs font-semibold text-slate-100 hover:bg-slate-800"
              >
                {browserPerm === "granted" ? "Browser Alerts: ON" : "Enable Browser Alerts"}
              </button>
            )}
            <button
              onClick={sendTest}
              className="rounded-md bg-sky-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-sky-400"
            >
              Send Test Alert
            </button>
          </div>
        }
      >
        {msg && <div className="mb-3 rounded-lg border border-sky-500/35 bg-sky-500/10 px-3 py-2 text-xs text-sky-200">{msg}</div>}
        <div className="flex flex-wrap items-center gap-3 text-xs">
          <Badge variant={tg?.enabled ? "good" : "warn"}>Telegram: {tg?.status ?? "NOT_CONFIGURED"}</Badge>
          <Badge variant={browserPerm === "granted" ? "good" : "neutral"}>Browser: {browserPerm.toUpperCase()}</Badge>
          <span className="text-terminal-muted">Bot Token: <span className="font-mono text-slate-200">{tg?.bot_token_masked || "Not configured in env"}</span></span>
        </div>
        {!tg?.enabled && (
          <div className="mt-3 rounded-lg border border-terminal-border bg-terminal-surface p-3 text-[11px] text-slate-300">
            For <b>phone alerts even when your browser is closed</b>, set these 3 Environment Variables in Render:
            <span className="ml-1 font-mono text-sky-300">TELEGRAM_ENABLED=true</span>,{" "}
            <span className="font-mono text-sky-300">TELEGRAM_BOT_TOKEN</span>,{" "}
            <span className="font-mono text-sky-300">TELEGRAM_CHAT_ID</span>.
          </div>
        )}
      </Panel>
      <Panel title="Notification History">
        <div className="space-y-2 text-xs">
          {items.map((n) => (
            <div key={n.id} className="rounded-lg border border-terminal-border bg-terminal-surface p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-slate-100">{n.title}</span>
                <div className="flex items-center gap-1.5">
                  <Badge>{n.channel}</Badge>
                  <Badge variant={n.severity === "CRITICAL" ? "bad" : n.severity === "WARN" ? "warn" : "neutral"}>{n.severity}</Badge>
                </div>
              </div>
              <p className="mt-1 text-slate-300">{n.message}</p>
            </div>
          ))}
        </div>
      </Panel>
    </div>
  );
}

export function LogsScreen() {
  const [level, setLevel] = useState("ALL");
  const [logs, setLogs] = useState<SystemLogItem[]>([]);
  const [audits, setAudits] = useState<AuditLogItem[]>([]);

  useEffect(() => {
    api.getLogs(level).then((r) => setLogs(r.items)).catch(() => {});
    api.getAuditLogs().then((r) => setAudits(r.items)).catch(() => {});
  }, [level]);

  return (
    <div className="space-y-4">
      <Panel
        title="System Logs"
        right={
          <select value={level} onChange={(e) => setLevel(e.target.value)} className="rounded-md border border-terminal-border bg-terminal-surface px-2 py-1 text-xs">
            {["ALL", "INFO", "WARN", "ERROR", "CRITICAL"].map((l) => <option key={l} value={l}>{l}</option>)}
          </select>
        }
      >
        <div className="space-y-1.5 text-xs">
          {logs.map((l) => (
            <div key={l.id} className="rounded border border-terminal-border/70 bg-terminal-surface px-3 py-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant={l.level === "CRITICAL" || l.level === "ERROR" ? "bad" : "neutral"}>{l.level}</Badge>
                <span className="font-mono text-[11px] text-sky-300">{l.module}</span>
                <span className="text-[11px] text-slate-500">{l.created_at}</span>
              </div>
              <div className="mt-1 text-slate-200">{l.message}</div>
            </div>
          ))}
        </div>
      </Panel>
      <Panel title="Immutable Audit Trail">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-terminal-border text-terminal-muted">
              <tr><th className="py-2 pr-3">Action</th><th className="py-2 pr-3">Resource</th><th className="py-2 pr-3">Actor</th><th className="py-2 pr-3">Status</th><th className="py-2">Timestamp</th></tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60">
              {audits.map((a) => (
                <tr key={a.id}>
                  <td className="py-2 pr-3 font-mono text-[11px]">{a.action}</td>
                  <td className="py-2 pr-3">{a.resource}</td>
                  <td className="py-2 pr-3 text-slate-400">{a.actor}</td>
                  <td className="py-2 pr-3"><Badge variant={a.status === "BLOCKED" ? "bad" : "good"}>{a.status}</Badge></td>
                  <td className="py-2 text-slate-400">{a.created_at}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}

export function SettingsScreen() {
  const [items, setItems] = useState<Array<{ key: string; value: unknown; category: string; description: string }>>([]);
  const [backups, setBackups] = useState<BackupListResponse | null>(null);
  const [msg, setMsg] = useState("");

  const loadBackups = () => {
    api.getBackups().then(setBackups).catch(() => {});
  };

  useEffect(() => {
    api.getSettings().then((r) => setItems(r.items)).catch(() => {});
    loadBackups();
  }, []);

  const createBackupNow = async () => {
    setMsg("");
    try {
      const res = await api.createBackup();
      setMsg(`Backup created: ${res.file} (${res.counts.trades} trades, ${res.counts.capital_ledger} ledger rows).`);
      loadBackups();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "Backup creation failed.");
    }
  };

  return (
    <div className="space-y-4">
      <Panel
        title="Database Persistence & Automatic Backups"
        subtitle={backups?.persistence_note ?? "Checking database dialect and backup snapshots..."}
        right={
          <button
            onClick={createBackupNow}
            className="rounded-md bg-sky-500 px-3 py-1.5 text-xs font-semibold text-slate-950 hover:bg-sky-400"
          >
            Create Backup Now
          </button>
        }
      >
        {msg && <div className="mb-3 rounded-lg border border-sky-500/35 bg-sky-500/10 px-3 py-2 text-xs text-sky-200">{msg}</div>}
        <div className="mb-3 flex flex-wrap items-center gap-2 text-xs">
          <Badge variant={backups?.durable_postgres_active ? "good" : "warn"}>
            DB: {backups?.database_dialect?.toUpperCase() ?? "UNKNOWN"}
          </Badge>
          <Badge variant={backups?.durable_postgres_active ? "good" : "simulated"}>
            {backups?.durable_postgres_active ? "DURABLE POSTGRES" : "SET DATABASE_URL FOR DURABLE POSTGRES"}
          </Badge>
          <span className="text-slate-400">Snapshots saved: {backups?.items.length ?? 0}</span>
        </div>
        {(backups?.items.length ?? 0) > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[480px] text-left text-xs">
              <thead className="border-b border-terminal-border text-terminal-muted">
                <tr><th className="py-1.5 pr-3">Snapshot File</th><th className="py-1.5 pr-3">Size</th><th className="py-1.5">Modified (UTC)</th></tr>
              </thead>
              <tbody className="divide-y divide-terminal-border/60">
                {backups!.items.slice(0, 10).map((b) => (
                  <tr key={b.file}>
                    <td className="py-1.5 pr-3 font-mono text-[11px] text-sky-300">{b.file}</td>
                    <td className="py-1.5 pr-3 tabular-nums">{(b.size_bytes / 1024).toFixed(1)} KB</td>
                    <td className="py-1.5 text-slate-400">{b.modified_utc.slice(0, 19).replace("T", " ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel title="Platform Settings" subtitle="Safety-protected keys cannot be altered from generic settings API">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-terminal-border text-terminal-muted">
              <tr><th className="py-2 pr-3">Category</th><th className="py-2 pr-3">Key</th><th className="py-2 pr-3">Value</th><th className="py-2">Description</th></tr>
            </thead>
            <tbody className="divide-y divide-terminal-border/60">
              {items.map((s) => (
                <tr key={s.key}>
                  <td className="py-2 pr-3"><Badge>{s.category}</Badge></td>
                  <td className="py-2 pr-3 font-mono text-[11px] text-sky-300">{s.key}</td>
                  <td className="py-2 pr-3 font-mono text-[11px]">{JSON.stringify(s.value)}</td>
                  <td className="py-2 text-slate-400">{s.description}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}
