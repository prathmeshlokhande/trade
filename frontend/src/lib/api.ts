const API_BASE = "";

export async function safeFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  const contentType = res.headers.get("content-type") || "";
  if (!res.ok || !contentType.includes("application/json")) {
    let message = `HTTP ${res.status} (${path})`;
    if (contentType.includes("application/json")) {
      try {
        const data = await res.json();
        if (typeof data.detail === "string") message = data.detail;
        else if (data.detail?.error) message = data.detail.error;
      } catch {
        // ignore JSON parse errors
      }
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  return safeFetchJson<T>(path, init);
}

export const api = {
  getOverview: (mode: import("../types/api").TradingMode = "PAPER_RESEARCH") =>
    request<import("../types/api").OverviewData>(`/api/v1/system/overview?mode=${encodeURIComponent(mode)}`),
  getLivePaper: (mode: import("../types/api").TradingMode = "PAPER_RESEARCH") =>
    request<import("../types/api").LivePaperSnapshot>(`/api/v1/trading/live-paper?mode=${encodeURIComponent(mode)}`),
  getBackups: () => request<import("../types/api").BackupListResponse>("/api/v1/system/backups"),
  createBackup: () =>
    request<{ file: string; path: string; created_at_utc: string; counts: Record<string, number> }>("/api/v1/system/backups/create", {
      method: "POST",
    }),
  getWatch: () =>
    request<{
      market_status: import("../types/api").MarketStatus;
      data_source: string;
      status: string;
      data_provider: string;
      is_live_data: boolean;
      ws_connected: boolean;
      ws_state: string;
      token_configured: boolean;
      items: import("../types/api").WatchQuote[];
    }>("/api/v1/market/watch"),
  getStatusCards: () => request<import("../types/api").StatusCardsResponse>("/api/v1/market/status-cards"),
  getInstruments: () =>
    request<{
      items: Array<{
        id: number;
        symbol: string;
        instrument_key?: string | null;
        display_name: string;
        exchange: string;
        lot_size: number;
        tick_size: number;
        strike_step: number;
        lot_size_verified: boolean;
        verified_from_master?: boolean;
      }>;
      instrument_master_loaded?: boolean;
      instrument_master_count?: number;
      note: string;
    }>("/api/v1/market/instruments"),
  getCandles: (symbol: string, timeframe: string) =>
    request<{
      symbol: string;
      timeframe: string;
      status: string;
      data_source: string;
      data_provider: string;
      is_live_data: boolean;
      disclaimer: string;
      candles: import("../types/api").CandlePoint[];
      overlays?: import("../types/api").CandleOverlays | null;
      indicators?: Record<string, number | string | null> | null;
    }>(`/api/v1/market/candles?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}&limit=90`),
  getHealthDetail: () => request<import("../types/api").HealthDetailResponse>("/api/v1/engines/health-detail"),
  calculateRiskPreview: (payload: {
    entry_price: number;
    stop_loss_price: number;
    target_price: number;
    lot_size: number;
    available_capital: number;
    max_risk_inr: number;
    exchange: "NSE" | "BSE";
    half_spread_points: number;
  }) =>
    request<{
      sizing: Record<string, unknown>;
      one_lot_sl_charges: Record<string, number>;
    }>("/api/v1/engines/risk-calculator", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getOptionChain: (symbol: string) =>
    request<import("../types/api").OptionChainResponse>(`/api/v1/market/option-chain?symbol=${encodeURIComponent(symbol)}`),
  getSignals: () => request<{ items: Array<Record<string, unknown>>; note: string }>("/api/v1/trading/signals"),
  getPositions: (mode?: string) =>
    request<{ items: Array<Record<string, unknown>> }>(mode ? `/api/v1/trading/positions?mode=${encodeURIComponent(mode)}` : "/api/v1/trading/positions"),
  getOrders: (mode?: string) =>
    request<{ items: Array<Record<string, unknown>> }>(mode ? `/api/v1/trading/orders?mode=${encodeURIComponent(mode)}` : "/api/v1/trading/orders"),
  getTrades: (mode?: string) =>
    request<{ items: Array<Record<string, unknown>> }>(mode ? `/api/v1/trading/trades?mode=${encodeURIComponent(mode)}` : "/api/v1/trading/trades"),
  getRiskEvents: () => request<{ items: Array<Record<string, unknown>> }>("/api/v1/trading/risk-events"),
  getLiveReadiness: () => request<import("../types/api").LiveReadiness>("/api/v1/trading/live-readiness"),
  requestModeChange: (target_mode: "PAPER" | "BACKTEST" | "LIVE", reason = "") =>
    request<{ mode: string; message: string }>("/api/v1/system/mode/request", {
      method: "POST",
      body: JSON.stringify({ target_mode, reason }),
    }),
  getStrategies: () => request<{ items: import("../types/api").StrategyItem[] }>("/api/v1/strategies"),
  toggleStrategy: (code: string, is_enabled: boolean) =>
    request<{ code: string; is_enabled: boolean; note: string }>(`/api/v1/strategies/${encodeURIComponent(code)}`, {
      method: "PATCH",
      body: JSON.stringify({ is_enabled }),
    }),
  getRiskConfig: () => request<import("../types/api").RiskConfig>("/api/v1/system/risk-config"),
  updateRiskConfig: (payload: Partial<import("../types/api").RiskConfig>) =>
    request<import("../types/api").RiskConfig>("/api/v1/system/risk-config", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  activateKillSwitch: (reason: string) =>
    request<{ kill_switch_active: boolean; reason: string }>("/api/v1/system/kill-switch/activate", {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  resetKillSwitch: (reason: string) =>
    request<{ kill_switch_active: boolean }>("/api/v1/system/kill-switch/reset", {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  getPerformance: () =>
    request<{
      starting_capital: number;
      buckets: Record<string, import("../types/api").PerformanceBucket>;
      has_trades: boolean;
      disclaimer: string;
    }>("/api/v1/analytics/performance"),
  getCapitalLedger: () => request<import("../types/api").CapitalLedgerResponse>("/api/v1/analytics/capital-ledger"),
  addCapitalEntry: (entry_type: "DEPOSIT" | "WITHDRAWAL", amount: number, description: string) =>
    request<{ id: number; balance_after: number; reference_id: string }>("/api/v1/analytics/capital-ledger/entry", {
      method: "POST",
      body: JSON.stringify({ entry_type, amount, description }),
    }),
  getBacktests: () => request<{ items: Array<Record<string, unknown>>; note: string }>("/api/v1/analytics/backtests"),
  getBrokers: () => request<{ items: import("../types/api").BrokerItem[]; security_note: string }>("/api/v1/integrations/brokers"),
  toggleBroker: (code: string, is_enabled: boolean) =>
    request<{ broker_code: string; is_enabled: boolean }>(`/api/v1/integrations/brokers/${encodeURIComponent(code)}`, {
      method: "PATCH",
      body: JSON.stringify({ is_enabled }),
    }),
  getNotifications: () =>
    request<{
      telegram: {
        enabled: boolean;
        bot_token_configured: boolean;
        bot_token_masked: string;
        chat_id_configured: boolean;
        status: string;
      };
      items: import("../types/api").NotificationItem[];
    }>("/api/v1/integrations/notifications"),
  sendTestNotification: () =>
    request<{ dashboard_recorded: boolean; telegram: { sent: boolean; status?: string; error?: string } }>("/api/v1/integrations/notifications/test", {
      method: "POST",
    }),
  getLogs: (level = "ALL") =>
    request<{ items: import("../types/api").SystemLogItem[] }>(`/api/v1/system/logs?level=${encodeURIComponent(level)}`),
  getAuditLogs: () => request<{ items: import("../types/api").AuditLogItem[] }>("/api/v1/system/audit-logs"),
  getSettings: () =>
    request<{
      items: Array<{
        key: string;
        value: unknown;
        category: string;
        description: string;
        updated_at: string;
      }>;
    }>("/api/v1/system/settings"),
  updateSetting: (key: string, value: unknown) =>
    request<{ key: string; value: unknown }>(`/api/v1/system/settings/${encodeURIComponent(key)}`, {
      method: "PUT",
      body: JSON.stringify({ value }),
    }),
};

export function createStreamWebSocket(
  onMessage: (data: unknown) => void,
  onStatus: (connected: boolean) => void,
  mode: import("../types/api").TradingMode = "PAPER_RESEARCH",
) {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const url = `${protocol}//${window.location.host}/ws/stream?mode=${encodeURIComponent(mode)}`;
  let closed = false;
  let ws: WebSocket | null = null;
  let timer: number | undefined;

  const connect = () => {
    if (closed) return;
    ws = new WebSocket(url);
    ws.onopen = () => onStatus(true);
    ws.onmessage = (evt) => {
      try {
        onMessage(JSON.parse(evt.data));
      } catch {
        // ignore malformed message
      }
    };
    ws.onerror = () => onStatus(false);
    ws.onclose = () => {
      onStatus(false);
      if (!closed) {
        timer = window.setTimeout(connect, 2500);
      }
    };
  };

  connect();
  return () => {
    closed = true;
    if (timer) window.clearTimeout(timer);
    ws?.close();
  };
}
