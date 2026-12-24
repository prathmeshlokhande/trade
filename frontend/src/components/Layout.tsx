import type { ReactNode } from "react";
import {
  Activity,
  BarChart3,
  Bell,
  BookOpen,
  CandlestickChart as CandleIcon,
  Cpu,
  FlaskConical,
  Gauge,
  History,
  Layers,
  LayoutDashboard,
  Lock,
  PlayCircle,
  Plug,
  ScrollText,
  Settings,
  ShieldAlert,
  TrendingUp,
  Wallet,
  Wifi,
  WifiOff,
} from "lucide-react";
import type { ScreenId, TradingMode } from "../types/api";
import { Badge, DataStatusBadge } from "./ui";

export const NAV_ITEMS: Array<{ id: ScreenId; label: string; group: string; icon: typeof LayoutDashboard }> = [
  { id: "overview", label: "Overview Dashboard", group: "Monitor", icon: LayoutDashboard },
  { id: "market-watch", label: "Live Market Watch", group: "Monitor", icon: TrendingUp },
  { id: "charts", label: "Candlestick Charts", group: "Monitor", icon: CandleIcon },
  { id: "option-chain", label: "Option Chain", group: "Monitor", icon: Layers },
  { id: "signals", label: "Trading Signals", group: "Execution", icon: Activity },
  { id: "positions", label: "Active Positions", group: "Execution", icon: Gauge },
  { id: "orders", label: "Order Book", group: "Execution", icon: BookOpen },
  { id: "trades", label: "Trade History", group: "Execution", icon: History },
  { id: "strategies", label: "Strategy Management", group: "Quant", icon: Cpu },
  { id: "backtesting", label: "Backtesting", group: "Quant", icon: FlaskConical },
  { id: "paper-trading", label: "Paper Trading", group: "Modes", icon: PlayCircle },
  { id: "live-trading", label: "Live Trading", group: "Modes", icon: Lock },
  { id: "risk", label: "Risk Management", group: "Control", icon: ShieldAlert },
  { id: "analytics", label: "Performance Analytics", group: "Control", icon: BarChart3 },
  { id: "capital", label: "Capital Management", group: "Control", icon: Wallet },
  { id: "brokers", label: "Broker Configuration", group: "System", icon: Plug },
  { id: "notifications", label: "Notifications", group: "System", icon: Bell },
  { id: "logs", label: "System Logs", group: "System", icon: ScrollText },
  { id: "settings", label: "Settings", group: "System", icon: Settings },
];

export function Layout({
  activeScreen,
  onSelectScreen,
  mode,
  selectedMode,
  onSelectMode,
  killSwitchActive,
  dataSource,
  wsConnected,
  marketStatus,
  children,
}: {
  activeScreen: ScreenId;
  onSelectScreen: (id: ScreenId) => void;
  mode: string;
  selectedMode: TradingMode;
  onSelectMode: (m: TradingMode) => void;
  killSwitchActive: boolean;
  dataSource: string;
  wsConnected: boolean;
  marketStatus: string;
  children: ReactNode;
}) {
  const groups = Array.from(new Set(NAV_ITEMS.map((i) => i.group)));

  return (
    <div className="flex min-h-screen bg-terminal-bg text-slate-100">
      <aside className="hidden w-64 shrink-0 border-r border-terminal-border bg-terminal-surface lg:flex lg:flex-col">
        <div className="border-b border-terminal-border px-4 py-4">
          <div className="text-sm font-bold tracking-wider text-sky-300">AI ALGO TRADING PRO</div>
          <div className="mt-1 text-[11px] text-terminal-muted">NSE / BSE Index Options Platform</div>
        </div>
        <nav className="flex-1 space-y-4 overflow-y-auto px-3 py-4">
          {groups.map((group) => (
            <div key={group}>
              <div className="mb-1.5 px-2 text-[10px] font-semibold uppercase tracking-widest text-slate-500">
                {group}
              </div>
              <div className="space-y-0.5">
                {NAV_ITEMS.filter((i) => i.group === group).map((item) => {
                  const Icon = item.icon;
                  const active = activeScreen === item.id;
                  return (
                    <button
                      key={item.id}
                      onClick={() => onSelectScreen(item.id)}
                      className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs font-medium transition ${
                        active
                          ? "bg-sky-500/15 text-sky-200 ring-1 ring-sky-500/35"
                          : "text-slate-300 hover:bg-slate-800/70 hover:text-white"
                      }`}
                    >
                      <Icon className="h-3.5 w-3.5 shrink-0" />
                      <span className="truncate">{item.label}</span>
                      {item.id === "live-trading" && (
                        <span className="ml-auto text-[9px] font-bold text-rose-400">LOCK</span>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>
        <div className="border-t border-terminal-border p-3 text-[11px] text-terminal-muted">
          Upstox V3 Read-Only • Live Orders Locked
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-2 border-b border-terminal-border bg-terminal-surface/95 px-4 py-3 backdrop-blur">
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Navigate screen"
              value={activeScreen}
              onChange={(e) => onSelectScreen(e.target.value as ScreenId)}
              className="rounded-lg border border-terminal-border bg-terminal-card px-2 py-1 text-xs text-slate-100 lg:hidden"
            >
              {NAV_ITEMS.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
            <div className="rounded-md border px-2.5 py-1 text-xs font-bold tracking-wider shadow-sm"
              style={{
                borderColor: killSwitchActive ? "#f43f5e" : selectedMode === "PAPER_RESEARCH" ? "#a855f7" : "#38bdf8",
                backgroundColor: killSwitchActive ? "rgba(244,63,94,0.18)" : selectedMode === "PAPER_RESEARCH" ? "rgba(168,85,247,0.16)" : "rgba(56,189,248,0.15)",
                color: killSwitchActive ? "#fda4af" : selectedMode === "PAPER_RESEARCH" ? "#d8b4fe" : "#7dd3fc",
              }}
            >
              {killSwitchActive
                ? "HALTED — KILL SWITCH ACTIVE"
                : selectedMode === "PAPER_RESEARCH"
                  ? "PAPER_RESEARCH"
                  : selectedMode === "DEMO"
                    ? "DEMO / SANDBOX"
                    : `${mode} TRADING`}
            </div>
            <div className="flex items-center rounded-md border border-terminal-border bg-terminal-card p-0.5 text-[10px]" aria-label="Trading mode selector">
              {(["PAPER_RESEARCH", "PAPER", "DEMO"] as TradingMode[]).map((m) => (
                <button
                  key={m}
                  onClick={() => onSelectMode(m)}
                  className={`rounded px-2 py-0.5 font-semibold transition ${
                    selectedMode === m
                      ? "bg-sky-500 text-slate-950"
                      : "text-slate-300 hover:text-white"
                  }`}
                >
                  {m === "PAPER_RESEARCH" ? "RESEARCH" : m}
                </button>
              ))}
            </div>
            <DataStatusBadge status={dataSource} />
            <Badge variant="neutral">MARKET: {marketStatus}</Badge>
          </div>
          <div className="flex items-center gap-2 text-xs">
            {wsConnected ? (
              <span className="inline-flex items-center gap-1 text-emerald-400">
                <Wifi className="h-3.5 w-3.5" /> WS Connected
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 text-amber-300">
                <WifiOff className="h-3.5 w-3.5" /> WS Offline
              </span>
            )}
            <Badge variant="live">LIVE: DISABLED</Badge>
          </div>
        </header>

        <main className="flex-1 space-y-4 overflow-x-hidden p-4 md:p-6">{children}</main>
      </div>
    </div>
  );
}
