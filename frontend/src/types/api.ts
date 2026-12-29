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

export type TradingMode = "PAPER_RESEARCH" | "PAPER" | "DEMO";

export interface LiveOpenTrade {
  id: number;
  trade_number: number;
  mode: string;
  entry_ts: string;
  entry_ts_ist: string;
  strategy_code: string;
  symbol: string;
  trading_symbol: string;
  option_type: string;
  strike: number;
  expiry_date: string;
  lot_size: number;
  quantity: number;
  lots: number;
  entry_price: number;
  current_price: number;
  stop_loss: number;
  initial_stop: number;
  target_price: number | null;
  target_mode: string;
  trailing_stop: number;
  deployed_capital: number;
  estimated_charges: number;
  unrealized_gross_pnl: number;
  unrealized_pnl: number;
  estimated_net_pnl: number;
  status: string;
  data_source: string;
  exchange_timestamp: string | null;
  instrument_key?: string | null;
  feed_mode?: string;
  option_feed_status?: string;
  option_tick_timestamp?: string | null;
  option_tick_received_timestamp?: string | null;
  option_tick_age_seconds?: number | null;
}

export interface LiveClosedTrade {
  id: number;
  trade_number: number;
  mode: string;
  strategy_code: string;
  symbol: string;
  trading_symbol: string;
  option_type: string;
  strike: number;
  expiry_date: string;
  lot_size: number;
  quantity: number;
  entry_price: number;
  exit_price: number;
  gross_pnl: number;
  total_charges: number;
  net_pnl: number;
  exit_reason: string;
  verification_status: string;
  entry_ts: string;
  exit_ts: string;
  entry_ts_ist: string;
  exit_ts_ist: string;
}

export interface LivePaperSnapshot {
  mode: TradingMode;
  config: {
    mode: string;
    badge: string;
    initial_virtual_capital_inr: number;
    max_risk_per_trade_inr: number | null;
    max_daily_loss_inr: number | null;
    max_trades_per_day: number | null;
    signal_based_unlimited: boolean;
    max_simultaneous_positions: number;
    mandatory_eod_squareoff_ist: string;
    live_trading_enabled: boolean;
  };
  data_integrity: {
    status: string;
    data_provider: string;
    ws_state: string;
    ws_connected: boolean;
    is_live_data: boolean;
    token_configured: boolean;
  };
  feed_status?: {
    index_feed: {
      status: string;
      provider: string;
      ws_connected: boolean;
      ws_state: string;
      last_exchange_timestamp: string | null;
      data_age_seconds: number | null;
    };
    option_feed: {
      status: string;
      provider: string;
      active_subscriptions: number;
      last_option_tick_timestamp: string | null;
      last_received_timestamp: string | null;
      data_age_seconds: number | null;
      is_stale_or_unavailable: boolean;
    };
  };
  summary: {
    starting_capital: number;
    initial_capital: number;
    current_capital: number;
    available_capital: number;
    invested_capital: number;
    trades_today: number;
    open_positions: number;
    closed_positions: number;
    total_trades: number;
    winning_trades: number;
    losing_trades: number;
    gross_profit: number;
    gross_loss: number;
    realized_gross_pnl: number;
    total_charges: number;
    realized_pnl: number;
    todays_pnl: number;
    today_realized_pnl: number;
    today_closed_trades?: number;
    today_open_trades?: number;
    today_winning_trades?: number;
    today_losing_trades?: number;
    today_gross_profit?: number;
    today_gross_loss?: number;
    today_charges?: number;
    today_win_rate_pct?: number | null;
    open_trade_feed_mode?: string;
    unrealized_gross_pnl: number;
    estimated_open_charges: number;
    unrealized_pnl: number;
    total_net_pnl: number;
    win_rate_pct: number | null;
    gross_profit_factor: number | null;
    net_profit_factor: number | null;
    profit_factor: number | null;
    max_drawdown_pct: number | null;
    max_profit_trade: number;
    worst_loss_trade: number;
    worst_case_loss_exposure: number;
    avg_profit_per_trade: number | null;
    avg_loss_per_trade: number | null;
    avg_net_per_trade: number | null;
    reconciliation_ok: boolean;
    reconciliation_diff: number;
  };
  open_trades: LiveOpenTrade[];
  recently_closed: LiveClosedTrade[];
  all_trades: LiveClosedTrade[];
  eod_summary?: {
    date_ist: string;
    finalized_trades_today: number;
    today_realized_net_pnl: number;
    today_charges: number;
    daily_capital_balance: number;
    today_win_rate_pct: number | null;
    max_drawdown_pct: number | null;
    note: string;
  };
  updated_at_utc: string;
}

export interface BackupListResponse {
  database_dialect: string;
  durable_postgres_active: boolean;
  persistence_note: string;
  items: Array<{
    file: string;
    size_bytes: number;
    modified_utc: string;
  }>;
}

export interface RiskConfig {
  initial_capital_inr: number;
  max_risk_per_trade_inr: number | null;
  max_daily_loss_inr: number | null;
  max_trades_per_day: number | null;
  signal_based_unlimited?: boolean;
  badge?: string;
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
  selected_mode?: TradingMode;
  cards: {
    current_capital: number;
    starting_capital: number;
    todays_pnl: number;
    realized_pnl?: number;
    unrealized_pnl?: number;
    unrealized_gross_pnl?: number;
    total_charges?: number;
    total_pnl: number;
    available_balance: number;
    deployed_capital: number;
    active_positions: number;
    trades_today?: number;
    winning_trades?: number;
    losing_trades?: number;
    win_rate_pct: number | null;
    max_drawdown_pct: number | null;
    profit_factor: number | null;
    gross_profit_factor?: number | null;
    net_profit_factor?: number | null;
    total_trades: number;
    market_status: MarketStatus;
    broker_connection_status: string;
    data_freshness: {
      data_source: string;
      data_provider?: string;
      is_live_data: boolean;
      label: string;
      staleness_seconds: number | null;
      ws_connected?: boolean;
      ws_state?: string;
      token_configured?: boolean;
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
  display_name?: string;
  instrument_key?: string | null;
  exchange: string;
  data_provider: string;
  data_source: string;
  status: string;
  is_live_data: boolean;
  reason?: string;
  ltp: number | null;
  prev_close?: number | null;
  change: number | null;
  change_pct: number | null;
  bid: number | null;
  ask: number | null;
  spread?: number | null;
  volume?: number | null;
  oi?: number | null;
  exchange_timestamp: string | null;
  provider_timestamp?: string | null;
  server_received_timestamp?: string | null;
  data_age_seconds: number | null;
  timestamp_ist: string | null;
  disclaimer?: string;
}

export interface StatusCardsResponse {
  market_status: MarketStatus;
  nifty: WatchQuote | null;
  banknifty: WatchQuote | null;
  sensex: WatchQuote | null;
  india_vix: WatchQuote | null;
  option_snapshot: {
    symbol: string;
    status: string;
    expiry_date: string | null;
    atm_strike: number | null;
    actual_option_premium: number | null;
    bid: number | null;
    ask: number | null;
    spread: number | null;
    open_interest: number | null;
    pcr_oi: number | null;
    pcr_consistent_expiry: boolean;
    message: string | null;
  };
  last_exchange_update_ist: string | null;
  websocket_health: {
    connected: boolean;
    state: string;
    reconnect_attempts: number;
    duplicate_ticks_rejected: number;
    last_error: string | null;
    token_configured: boolean;
  };
  overall_status: string;
  is_live_data: boolean;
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
  instrument_key?: string | null;
  ltp: number | null;
  bid: number | null;
  ask: number | null;
  spread?: number | null;
  volume: number | null;
  oi: number | null;
  change_in_oi: number | null;
  iv: number | null;
  delta: number | null;
  gamma: number | null;
  theta: number | null;
  vega: number | null;
}

export interface OptionChainRow {
  strike: number;
  expiry_date?: string | null;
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
  pcr_oi: number | null;
  pcr_volume: number | null;
  max_pain: number | null;
  call_oi_wall: number | null;
  put_oi_wall: number | null;
  total_ce_oi: number | null;
  total_pe_oi: number | null;
  expiry_date?: string;
  consistent_expiry?: boolean;
}

export interface OptionChainResponse {
  symbol: string;
  instrument_key?: string;
  spot_price: number | null;
  atm_strike: number | null;
  expiry_date: string | null;
  pcr_oi: number | null;
  pcr_consistent_expiry?: boolean;
  data_provider?: string;
  data_source: string;
  status: string;
  is_live_data: boolean;
  exchange_timestamp?: string | null;
  timestamp_ist: string | null;
  disclaimer: string;
  rows: OptionChainRow[];
  analytics?: OptionChainAnalytics | null;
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
