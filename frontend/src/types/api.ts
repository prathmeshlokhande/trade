export type ScreenId =
  | "overview"
  | "market-watch"
  | "charts"
  | "option-chain"
  | "signals"
  | "positions"
  | "orders"
  | "trades"
  | "strategies"
  | "backtesting"
  | "paper-trading"
  | "live-trading"
  | "risk"
  | "analytics"
  | "capital"
  | "brokers"
  | "notifications"
  | "logs"
  | "settings";

export interface MarketStatus {
  is_open: boolean;
  status: string;
  session_hours: string;
  timestamp_ist: string;
}

export interface RiskConfig {
  initial_capital_inr: number;
  max_risk_per_trade_inr: number;
  max_daily_loss_inr: number;
  max_trades_per_day: number;
  min_risk_reward_ratio: number;
  max_simultaneous_positions: number;
  intraday_squareoff_time_ist: string;
  options_buying_only: boolean;
  kill_switch_active: boolean;
  kill_switch_reason: string;
  no_overnight_positions: boolean;
  no_averaging_down: boolean;
  no_martingale: boolean;
}

export interface LiveGate {
  id: string;
  label: string;
  passed: boolean;
  detail: string;
}

export interface LiveReadiness {
  live_trading_enabled: boolean;
  locked: boolean;
  gates: LiveGate[];
}

export interface OverviewData {
  cards: {
    current_capital: number;
    starting_capital: number;
    todays_pnl: number;
    total_pnl: number;
    available_balance: number;
    deployed_capital: number;
    active_positions: number;
    win_rate_pct: number | null;
    max_drawdown_pct: number | null;
    profit_factor: number | null;
    total_trades: number;
    market_status: MarketStatus;
    broker_connection_status: string;
    data_freshness: {
      data_source: string;
      is_live_data: boolean;
      label: string;
      staleness_seconds: number;
    };
    operating_mode: string;
    kill_switch_active: boolean;
  };
  verification_summary: {
    verified_trades: number;
    simulated_trades: number;
    unverified_trades: number;
    note: string;
  };
  risk_config: RiskConfig;
  live_readiness: LiveReadiness;
}

export interface WatchQuote {
  symbol: string;
  exchange: string;
  ltp: number;
  change: number;
  change_pct: number;
  bid: number;
  ask: number;
  india_vix_ref: number;
  data_source: string;
  is_live_data: boolean;
  freshness_seconds: number;
  timestamp_ist: string;
  disclaimer: string;
}

export interface CandlePoint {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface OptionLeg {
  ltp: number;
  bid: number;
  ask: number;
  volume: number;
  oi: number;
  change_in_oi: number;
  iv: number;
  delta: number;
  gamma: number;
  theta: number;
  vega: number;
}

export interface OptionChainRow {
  strike: number;
  is_atm: boolean;
  ce: OptionLeg;
  pe: OptionLeg;
}

export interface LinePoint {
  time: number;
  value: number;
}

export interface CandleOverlays {
  ema9: LinePoint[];
  ema21: LinePoint[];
  vwap: LinePoint[];
  bb_upper: LinePoint[];
  bb_lower: LinePoint[];
}

export interface OptionChainAnalytics {
  pcr_oi: number;
  pcr_volume: number;
  max_pain: number | null;
  call_oi_wall: number | null;
  put_oi_wall: number | null;
  total_ce_oi: number;
  total_pe_oi: number;
}

export interface OptionChainResponse {
  symbol: string;
  spot_price: number;
  atm_strike: number;
  expiry_date: string;
  pcr_oi: number;
  data_source: string;
  is_live_data: boolean;
  timestamp_ist: string;
  disclaimer: string;
  rows: OptionChainRow[];
  analytics?: OptionChainAnalytics;
}

export interface ReleaseGateItem {
  gate: number;
  name: string;
  status: string;
  passed: boolean;
  detail: string;
}

export interface HealthDetailResponse {
  status: string;
  live_trading_enabled: boolean;
  env: string;
  database: {
    dialect: string;
    ping_latency_ms: number;
  };
  event_bus: {
    topics: string[];
    subscriber_count: number;
    published_count: number;
    error_count: number;
    last_topic: string;
  };
  order_recovery: {
    open_orders_count: number;
    unknown_orders_count: number;
  };
  release_gates: ReleaseGateItem[];
  release_gates_passed: number;
  release_gates_total: number;
}

export interface StrategyItem {
  id: number;
  code: string;
  name: string;
  category: string;
  is_enabled: boolean;
  is_implemented: boolean;
  status: string;
  parameters: Record<string, unknown>;
  updated_at: string;
}

export interface BrokerItem {
  broker_code: string;
  display_name: string;
  is_enabled: boolean;
  supports_live: boolean;
  credentials_configured: boolean;
  has_api_key: boolean;
  has_api_secret: boolean;
  connection_status: string;
  compliance_notes: string;
}

export interface NotificationItem {
  id: number;
  channel: string;
  event_type: string;
  severity: string;
  title: string;
  message: string;
  status: string;
  created_at: string;
}

export interface SystemLogItem {
  id: number;
  level: string;
  module: string;
  message: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface AuditLogItem {
  id: number;
  actor: string;
  action: string;
  resource: string;
  status: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface PerformanceBucket {
  total_trades: number;
  winning_trades: number;
  losing_trades: number;
  win_rate_pct: number | null;
  gross_profit: number;
  gross_loss: number;
  total_charges: number;
  net_pnl: number;
  roi_pct: number;
  profit_factor: number | null;
  max_drawdown_pct: number | null;
  sharpe_ratio: number | null;
  sortino_ratio: number | null;
  expected_value_per_trade: number | null;
  avg_win: number | null;
  avg_loss: number | null;
  max_consecutive_losses: number;
}

export interface CapitalLedgerResponse {
  summary: {
    starting_capital: number;
    current_capital: number;
    available_capital: number;
    invested_capital: number;
    realized_profit: number;
    unrealized_profit: number;
    trading_charges: number;
    withdrawals: number;
    reinvest_profits: boolean;
    auto_scale_live_risk: boolean;
  };
  items: Array<{
    id: number;
    entry_type: string;
    amount: number;
    balance_after: number;
    mode: string;
    reference_id: string | null;
    description: string;
    verification_status: string;
    created_at: string;
  }>;
}
