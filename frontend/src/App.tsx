import { useCallback, useEffect, useState } from "react";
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

  const refreshOverview = useCallback(() => {
    api.getOverview(selectedMode).then(setOverview).catch(() => {});
    api.getLivePaper(selectedMode).then(setLivePaper).catch(() => {});
    api.getStatusCards().then(setStatusCards).catch(() => {});
  }, [selectedMode]);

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
          setLivePaper(envelope.live_paper);
        }
      },
      setWsConnected,
      selectedMode,
    );

    return () => {
      dispose();
    };
  }, [refreshOverview, selectedMode]);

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
      {renderScreen()}
    </Layout>
  );
}
