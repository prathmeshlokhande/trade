import { useCallback, useEffect, useState } from "react";
import { Layout } from "./components/Layout";
import { api, createStreamWebSocket } from "./lib/api";
import type { OverviewData, ScreenId, StatusCardsResponse, WatchQuote } from "./types/api";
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
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [quotes, setQuotes] = useState<WatchQuote[]>([]);
  const [statusCards, setStatusCards] = useState<StatusCardsResponse | null>(null);
  const [wsConnected, setWsConnected] = useState(false);

  const refreshOverview = useCallback(() => {
    api.getOverview().then(setOverview).catch(() => {});
    api.getStatusCards().then(setStatusCards).catch(() => {});
  }, []);

  useEffect(() => {
    refreshOverview();
    api.getWatch().then((r) => setQuotes(r.items)).catch(() => {});

    const dispose = createStreamWebSocket(
      (msg) => {
        const envelope = msg as { payload?: WatchQuote[] };
        if (Array.isArray(envelope.payload)) {
          setQuotes(envelope.payload);
        }
      },
      setWsConnected,
    );

    const poll = window.setInterval(refreshOverview, 15000);
    return () => {
      dispose();
      window.clearInterval(poll);
    };
  }, [refreshOverview]);

  const renderScreen = () => {
    switch (activeScreen) {
      case "overview":
        return <OverviewScreen overview={overview} quotes={quotes} statusCards={statusCards} onNavigate={setActiveScreen} />;
      case "market-watch":
        return <MarketWatchScreen quotes={quotes} />;
      case "charts":
        return <ChartsScreen />;
      case "option-chain":
        return <OptionChainScreen />;
      case "signals":
        return <SignalsScreen />;
      case "positions":
        return <PositionsScreen />;
      case "orders":
        return <OrdersScreen />;
      case "trades":
        return <TradesScreen />;
      case "strategies":
        return <StrategiesScreen />;
      case "backtesting":
        return <BacktestingScreen />;
      case "paper-trading":
        return <PaperTradingScreen mode={overview?.cards.operating_mode ?? "PAPER"} onModeChanged={refreshOverview} />;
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
      mode={overview?.cards.operating_mode ?? "PAPER"}
      killSwitchActive={overview?.cards.kill_switch_active ?? false}
      dataSource={statusCards?.overall_status ?? overview?.cards.data_freshness.data_source ?? "DATA UNAVAILABLE"}
      wsConnected={wsConnected}
      marketStatus={overview?.cards.market_status.status ?? "CHECKING"}
    >
      {renderScreen()}
    </Layout>
  );
}
