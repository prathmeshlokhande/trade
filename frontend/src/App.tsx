import { useCallback, useEffect, useRef, useState } from "react";
import { Layout } from "./components/Layout";
import { api, createStreamWebSocket } from "./lib/api";
import type { LivePaperSnapshot, OverviewData, ScreenId, StatusCardsResponse, TradingMode, WatchQuote } from "./types/api";
import { ChartsScreen, MarketWatchScreen, OptionChainScreen, OverviewScreen } from "./pages/MarketScreens";
import {
  BacktestingScreen,
  LiveTradingScreen,
  OrdersScreen,
  PaperTradingScreen,
  PositionsScreen,
  SignalsScreen,
  StrategiesScreen,
  TradesScreen,
} from "./pages/TradingAndModeScreens";
import {
  AnalyticsScreen,
  BrokersScreen,
  CapitalManagementScreen,
  LogsScreen,
  NotificationsScreen,
  RiskManagementScreen,
  SettingsScreen,
} from "./pages/SystemAndControlScreens";

export default function App() {
  const [activeScreen, setActiveScreen] = useState<ScreenId>("overview");
  const [selectedMode, setSelectedMode] = useState<TradingMode>("PAPER_RESEARCH");
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [livePaper, setLivePaper] = useState<LivePaperSnapshot | null>(null);
  const [quotes, setQuotes] = useState<WatchQuote[]>([]);
  const [statusCards, setStatusCards] = useState<StatusCardsResponse | null>(null);
  const [wsConnected, setWsConnected] = useState(false);
  const [toast, setToast] = useState<{ id: number; kind: "BUY" | "SELL"; title: string; body: string } | null>(null);
  const seenOpenIdsRef = useRef<Set<number> | null>(null);
  const seenClosedIdsRef = useRef<Set<number> | null>(null);

  const fireTradeAlert = useCallback((kind: "BUY" | "SELL", title: string, body: string) => {
    setToast({ id: Date.now(), kind, title, body });
    try {
      const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (AudioCtx) {
        const ctx = new AudioCtx();
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.frequency.value = kind === "BUY" ? 720 : 520;
        gain.gain.value = 0.08;
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start();
        osc.stop(ctx.currentTime + 0.18);
      }
    } catch {
      // ignore audio autoplay restrictions
    }
    try {
      if ("Notification" in window && Notification.permission === "granted") {
        new Notification(title, { body });
      }
    } catch {
      // ignore browser notification errors
    }
  }, []);

  const handleLivePaperUpdate = useCallback(
    (snap: LivePaperSnapshot) => {
      setLivePaper(snap);
      const curOpen = new Set(snap.open_trades.map((t) => t.id));
      const curClosed = new Set(snap.all_trades.map((t) => t.id));
      if (seenOpenIdsRef.current === null || seenClosedIdsRef.current === null) {
        seenOpenIdsRef.current = curOpen;
        seenClosedIdsRef.current = curClosed;
        return;
      }
      for (const ot of snap.open_trades) {
        if (!seenOpenIdsRef.current.has(ot.id)) {
          fireTradeAlert(
            "BUY",
            `BUY ${ot.trading_symbol}`,
            `Qty ${ot.quantity} @ ₹${ot.entry_price.toFixed(2)} | SL ₹${ot.stop_loss.toFixed(2)} (${ot.strategy_code})`,
          );
        }
      }
      for (const ct of snap.all_trades.slice(0, 5)) {
        if (!seenClosedIdsRef.current.has(ct.id)) {
          fireTradeAlert(
            "SELL",
            `SELL ${ct.trading_symbol} (${ct.exit_reason})`,
            `Exit ₹${ct.exit_price.toFixed(2)} | Net ₹${ct.net_pnl >= 0 ? "+" : ""}${ct.net_pnl.toFixed(2)}`,
          );
        }
      }
      seenOpenIdsRef.current = curOpen;
      seenClosedIdsRef.current = curClosed;
    },
    [fireTradeAlert],
  );

  useEffect(() => {
    seenOpenIdsRef.current = null;
    seenClosedIdsRef.current = null;
  }, [selectedMode]);

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 9000);
    return () => window.clearTimeout(t);
  }, [toast]);

  const refreshOverview = useCallback(() => {
    api.getOverview(selectedMode).then(setOverview).catch(() => {});
    api.getLivePaper(selectedMode).then(handleLivePaperUpdate).catch(() => {});
    api.getStatusCards().then(setStatusCards).catch(() => {});
  }, [selectedMode, handleLivePaperUpdate]);

  useEffect(() => {
    refreshOverview();
    api.getWatch().then((r) => setQuotes(r.items)).catch(() => {});

    const dispose = createStreamWebSocket(
      (msg) => {
        const envelope = msg as { payload?: WatchQuote[]; live_paper?: LivePaperSnapshot };
        if (Array.isArray(envelope.payload)) {
          setQuotes(envelope.payload);
        }
        if (envelope.live_paper && envelope.live_paper.mode === selectedMode) {
          handleLivePaperUpdate(envelope.live_paper);
        }
      },
      setWsConnected,
      selectedMode,
    );

    return () => {
      dispose();
    };
  }, [refreshOverview, selectedMode, handleLivePaperUpdate]);

  const marketOpen = Boolean(overview?.cards.market_status.is_open);
  const hasOpenTrade = (livePaper?.summary.open_positions ?? 0) > 0;
  useEffect(() => {
    const intervalMs = hasOpenTrade ? 3000 : marketOpen ? 5000 : 15000;
    const poll = window.setInterval(refreshOverview, intervalMs);
    return () => window.clearInterval(poll);
  }, [refreshOverview, marketOpen, hasOpenTrade]);

  const renderScreen = () => {
    switch (activeScreen) {
      case "overview":
        return (
          <OverviewScreen
            overview={overview}
            livePaper={livePaper}
            selectedMode={selectedMode}
            onSelectMode={setSelectedMode}
            onRefresh={refreshOverview}
            quotes={quotes}
            statusCards={statusCards}
            onNavigate={setActiveScreen}
          />
        );
      case "market-watch":
        return <MarketWatchScreen quotes={quotes} />;
      case "charts":
        return <ChartsScreen />;
      case "option-chain":
        return <OptionChainScreen />;
      case "signals":
        return <SignalsScreen />;
      case "positions":
        return <PositionsScreen selectedMode={selectedMode} livePaper={livePaper} onSelectMode={setSelectedMode} onRefresh={refreshOverview} />;
      case "orders":
        return <OrdersScreen selectedMode={selectedMode} />;
      case "trades":
        return <TradesScreen selectedMode={selectedMode} livePaper={livePaper} onSelectMode={setSelectedMode} onRefresh={refreshOverview} />;
      case "strategies":
        return <StrategiesScreen />;
      case "backtesting":
        return <BacktestingScreen />;
      case "paper-trading":
        return (
          <PaperTradingScreen
            mode={overview?.cards.operating_mode ?? selectedMode}
            selectedMode={selectedMode}
            livePaper={livePaper}
            onSelectMode={setSelectedMode}
            onModeChanged={refreshOverview}
          />
        );
      case "live-trading":
        return <LiveTradingScreen />;
      case "risk":
        return <RiskManagementScreen onUpdated={refreshOverview} />;
      case "analytics":
        return <AnalyticsScreen />;
      case "capital":
        return <CapitalManagementScreen onUpdated={refreshOverview} />;
      case "brokers":
        return <BrokersScreen />;
      case "notifications":
        return <NotificationsScreen />;
      case "logs":
        return <LogsScreen />;
      case "settings":
        return <SettingsScreen />;
    }
  };

  return (
    <Layout
      activeScreen={activeScreen}
      onSelectScreen={setActiveScreen}
      mode={overview?.cards.operating_mode ?? selectedMode}
      selectedMode={selectedMode}
      onSelectMode={setSelectedMode}
      killSwitchActive={overview?.cards.kill_switch_active ?? false}
      dataSource={statusCards?.overall_status ?? overview?.cards.data_freshness.data_source ?? "DATA UNAVAILABLE"}
      wsConnected={wsConnected}
      marketStatus={overview?.cards.market_status.status ?? "CHECKING"}
    >
      {toast && (
        <div
          role="alert"
          className={`fixed bottom-4 right-4 z-50 max-w-sm rounded-xl border px-4 py-3 text-xs shadow-2xl ${
            toast.kind === "BUY"
              ? "border-emerald-500/60 bg-slate-900/95 text-emerald-100"
              : "border-amber-500/60 bg-slate-900/95 text-amber-100"
          }`}
        >
          <div className="flex items-center justify-between gap-3">
            <span className="font-bold tracking-wide">{toast.title}</span>
            <button onClick={() => setToast(null)} className="text-slate-400 hover:text-white">✕</button>
          </div>
          <div className="mt-1 text-[11px] text-slate-300">{toast.body}</div>
        </div>
      )}
      {renderScreen()}
    </Layout>
  );
}
