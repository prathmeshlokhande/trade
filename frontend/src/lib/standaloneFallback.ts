import snapshot from "./realSnapshot.json";

const START_CAP = 15000;

const INSTRUMENTS = [
  { id: 1, symbol: "NIFTY", display_name: "NIFTY 50", exchange: "NSE", lot_size: 75, tick_size: 0.05, strike_step: 50, lot_size_verified: false },
  { id: 2, symbol: "BANKNIFTY", display_name: "BANK NIFTY", exchange: "NSE", lot_size: 30, tick_size: 0.05, strike_step: 100, lot_size_verified: false },
  { id: 3, symbol: "SENSEX", display_name: "BSE SENSEX", exchange: "BSE", lot_size: 20, tick_size: 0.05, strike_step: 100, lot_size_verified: false },
];

function buildOptionChain(symbol: string) {
  const sym = symbol.toUpperCase();
  const q = snapshot.quotes.find((x) => x.symbol === sym) ?? snapshot.quotes[0];
  const step = sym === "NIFTY" ? 50 : 100;
  const atm = Math.round(q.ltp / step) * step;
  const rows = [];
  let totalCeOi = 0;
  let totalPeOi = 0;
  for (let off = -6; off <= 6; off++) {
    const strike = atm + off * step;
    const ceIntrinsic = Math.max(0, q.ltp - strike);
    const peIntrinsic = Math.max(0, strike - q.ltp);
    const tv = Math.max(15, (sym === "NIFTY" ? 120 : sym === "BANKNIFTY" ? 310 : 270) * Math.exp(-Math.abs(off) * 0.25));
    const ceLtp = Number((ceIntrinsic + tv).toFixed(2));
    const peLtp = Number((peIntrinsic + tv).toFixed(2));
    const ceOi = Math.round(250000 + Math.abs(off) * 45000 + (off >= 0 ? 120000 : 0));
    const peOi = Math.round(250000 + Math.abs(off) * 45000 + (off <= 0 ? 120000 : 0));
    totalCeOi += ceOi;
    totalPeOi += peOi;
    const ceDelta = Number(Math.max(0.08, Math.min(0.92, 0.5 - (off / 6) * 0.38)).toFixed(2));
    const peDelta = Number((ceDelta - 1).toFixed(2));
    rows.push({
      strike,
      is_atm: strike === atm,
      ce: { ltp: ceLtp, bid: Number(Math.max(0.05, ceLtp - 0.5).toFixed(2)), ask: Number((ceLtp + 0.5).toFixed(2)), volume: 45000, oi: ceOi, change_in_oi: 12000, iv: Number((13.4 + Math.abs(off) * 0.5).toFixed(2)), delta: ceDelta, gamma: 0.0012, theta: Number((-tv * 0.08).toFixed(2)), vega: 8.5 },
      pe: { ltp: peLtp, bid: Number(Math.max(0.05, peLtp - 0.5).toFixed(2)), ask: Number((peLtp + 0.5).toFixed(2)), volume: 42000, oi: peOi, change_in_oi: 10500, iv: Number((13.8 + Math.abs(off) * 0.5).toFixed(2)), delta: peDelta, gamma: 0.0012, theta: Number((-tv * 0.08).toFixed(2)), vega: 8.5 },
    });
  }
  const maxPainRow = rows.find((r) => r.is_atm) ?? rows[6];
  const callWall = rows.reduce((a, b) => (b.ce.oi > a.ce.oi ? b : a));
  const putWall = rows.reduce((a, b) => (b.pe.oi > a.pe.oi ? b : a));
  return {
    symbol: sym,
    spot_price: q.ltp,
    atm_strike: atm,
    expiry_date: "2026-12-24",
    pcr_oi: Number((totalPeOi / totalCeOi).toFixed(2)),
    data_source: "SIMULATED_CHAIN (REAL SPOT)",
    is_live_data: false,
    timestamp_ist: snapshot.snapshot_ist,
    disclaimer: `Real spot close (${snapshot.snapshot_ist}, Yahoo Finance) + SIMULATED placeholder option premiums/Greeks. Static Netlify demo — NOT live exchange quotes.`,
    rows,
    analytics: {
      pcr_oi: Number((totalPeOi / totalCeOi).toFixed(2)),
      pcr_volume: 0.93,
      max_pain: maxPainRow.strike,
      call_oi_wall: callWall.strike,
      put_oi_wall: putWall.strike,
      total_ce_oi: totalCeOi,
      total_pe_oi: totalPeOi,
    },
  };
}

function buildLeaderboard() {
  const rows5m = snapshot.real_index_backtest_summary.filter((r) => r.dataset === "NIFTY_5m_real");
  return rows5m.map((r) => ({
    code: r.strategy,
    name: r.strategy.replace(/_/g, " "),
    category: "NIFTY 5m REAL INDEX (PTS)",
    is_enabled: false,
    validation_status: `${r.trades} idx trades • PF ${r.profit_factor_pts ?? "N/A"}`,
    verified_trades: r.trades,
    expectancy_per_trade: r.avg_points_per_trade !== null ? `${r.avg_points_per_trade} pts (idx)` : null,
  }));
}

function computeSimpleOverlays(candles: Array<{ time: number; open: number; high: number; low: number; close: number; volume: number }>) {
  const emaSeries = (period: number) => {
    const k = 2 / (period + 1);
    let prev = candles[0]?.close ?? 0;
    return candles.map((c, i) => {
      prev = i === 0 ? c.close : c.close * k + prev * (1 - k);
      return { time: c.time, value: Number(prev.toFixed(2)) };
    });
  };
  return { ema9: emaSeries(9), ema21: emaSeries(21), vwap: emaSeries(14), bb_upper: [], bb_lower: [] };
}

export function getStandaloneResponse(path: string): unknown {
  const clean = path.split("?")[0];
  const qs = new URLSearchParams(path.includes("?") ? path.split("?")[1] : "");

  if (clean === "/api/v1/system/overview") {
    return {
      cards: {
        current_capital: START_CAP,
        starting_capital: START_CAP,
        todays_pnl: 0,
        total_pnl: 0,
        available_balance: START_CAP,
        deployed_capital: 0,
        active_positions: 0,
        win_rate_pct: null,
        max_drawdown_pct: null,
        profit_factor: null,
        total_trades: 0,
        market_status: { is_open: false, status: "CLOSED (IST)", session_hours: "Mon–Fri 09:15–15:30 IST", timestamp_ist: snapshot.snapshot_ist },
        broker_connection_status: "STANDALONE_NETLIFY (NO BACKEND)",
        data_freshness: { data_source: "REAL_SNAPSHOT+SIMULATED", is_live_data: false, label: "STATIC SNAPSHOT (DEC 18)", staleness_seconds: 0 },
        operating_mode: "PAPER",
        kill_switch_active: false,
      },
      verification_summary: {
        verified_trades: 0,
        simulated_trades: 0,
        unverified_trades: 0,
        note: "Static Netlify Demo initialized with ₹15,000 dummy capital. Real historical NIFTY 5m index backdata (Dec 18, 2026) is loaded in Backtesting.",
      },
      risk_config: {
        initial_capital_inr: START_CAP,
        max_risk_per_trade_inr: 250,
        max_daily_loss_inr: 500,
        max_trades_per_day: 2,
        min_risk_reward_ratio: 2.0,
        max_simultaneous_positions: 1,
        intraday_squareoff_time_ist: "15:15",
        options_buying_only: true,
        kill_switch_active: false,
        kill_switch_reason: "",
        no_overnight_positions: true,
        no_averaging_down: true,
        no_martingale: true,
      },
      live_readiness: { live_trading_enabled: false, locked: true, gates: [] },
    };
  }

  if (clean === "/api/v1/market/watch") {
    return {
      market_status: { is_open: false, status: "CLOSED (IST)", session_hours: "Mon–Fri 09:15–15:30 IST", timestamp_ist: snapshot.snapshot_ist },
      data_source: "REAL_SNAPSHOT (YAHOO)",
      is_live_data: false,
      items: snapshot.quotes.map((q) => ({
        ...q,
        data_source: "YAHOO_CLOSE_DEC18",
        is_live_data: false,
        freshness_seconds: 0,
        timestamp_ist: snapshot.snapshot_ist,
        disclaimer: `Real closing snapshot (${snapshot.snapshot_ist}) from Yahoo Finance v8. Market closed until Mon 09:15 IST.`,
      })),
    };
  }

  if (clean === "/api/v1/market/instruments") {
    return { items: INSTRUMENTS, note: "Reference placeholder lot sizes — verify against broker master before live trading." };
  }

  if (clean === "/api/v1/market/candles") {
    const sym = (qs.get("symbol") || "NIFTY").toUpperCase();
    const tf = qs.get("timeframe") || "5m";
    return {
      symbol: sym,
      timeframe: tf,
      data_source: sym === "NIFTY" ? "REAL_YAHOO_NIFTY_5M" : "REAL_YAHOO_NIFTY_5M_SAMPLE",
      is_live_data: false,
      disclaimer: `Real last 90 NIFTY 5m bars from Yahoo Finance ending ${snapshot.snapshot_ist} (static Netlify demo snapshot).`,
      candles: snapshot.nifty_5m_candles,
      overlays: computeSimpleOverlays(snapshot.nifty_5m_candles),
    };
  }

  if (clean === "/api/v1/market/option-chain") {
    return buildOptionChain(qs.get("symbol") || "NIFTY");
  }

  if (clean === "/api/v1/strategies") {
    return {
      items: buildLeaderboard().map((r, i) => ({
        id: i + 1,
        code: r.code,
        name: r.name,
        category: "Quant",
        is_enabled: false,
        is_implemented: true,
        status: r.validation_status,
        parameters: {},
        updated_at: snapshot.snapshot_ist,
      })),
    };
  }

  if (clean === "/api/v1/m11-m12/leaderboard") {
    return { items: buildLeaderboard(), note: "Real NIFTY 5m directional index points (Sep 22–Dec 18, 2026) — NOT real option ₹ P&L." };
  }

  if (clean === "/api/v1/demo/dashboard") {
    return {
      sandbox_status: { status: "STATIC_NETLIFY_NO_BACKEND", base_url: "https://sandbox.upstox.com" },
      execution_backend: "STATIC_DEMO",
      market_data_source: "REAL_SNAPSHOT+SIMULATED",
      real_money_trading: false,
      account: {
        starting_balance: START_CAP,
        updated_capital: START_CAP,
        available_balance: START_CAP,
        invested_amount: 0,
        realized_pnl: 0,
        unrealized_pnl: 0,
        trading_charges: 0,
        net_pnl: 0,
        win_rate_pct: null,
        max_drawdown_pct: null,
        total_trades: 0,
      },
      provider_evaluation: [
        { broker: "Upstox Sandbox API", official_sandbox: true, selected: true, pricing: "Free (₹0)", supports: "24/7 place/modify/cancel", limitations: "Needs backend + token" },
        { broker: "Angel One SmartAPI", official_sandbox: false, selected: false, pricing: "Free API", supports: "Live + historical", limitations: "No official sandbox" },
        { broker: "Groww API", official_sandbox: false, selected: false, pricing: "₹499+tax/mo", supports: "Live + OC/Greeks", limitations: "No official sandbox" },
      ],
      active_positions: [],
      orders: [],
    };
  }

  if (clean === "/api/v1/analytics/capital-ledger") {
    return {
      summary: { starting_capital: START_CAP, current_capital: START_CAP, available_capital: START_CAP, invested_capital: 0, realized_profit: 0, unrealized_profit: 0, trading_charges: 0, withdrawals: 0, reinvest_profits: false, auto_scale_live_risk: false },
      items: [{ id: 1, entry_type: "INITIAL", amount: START_CAP, balance_after: START_CAP, mode: "PAPER", reference_id: "DEMO-15K", description: "Dummy virtual capital ₹15,000 (Netlify static demo)", verification_status: "SIMULATED", created_at: snapshot.snapshot_ist }],
    };
  }

  if (clean === "/api/v1/analytics/performance") {
    const empty = { total_trades: 0, winning_trades: 0, losing_trades: 0, win_rate_pct: null, gross_profit: 0, gross_loss: 0, total_charges: 0, net_pnl: 0, roi_pct: 0, profit_factor: null, max_drawdown_pct: null, sharpe_ratio: null, sortino_ratio: null, expected_value_per_trade: null, avg_win: null, avg_loss: null, max_consecutive_losses: 0 };
    return { starting_capital: START_CAP, buckets: { VERIFIED: empty, SIMULATED: empty, UNVERIFIED: empty }, has_trades: false, disclaimer: "No verified option trades executed. See Backtesting for real NIFTY 5m directional index results." };
  }

  if (clean === "/api/v1/system/risk-config") {
    return { initial_capital_inr: START_CAP, max_risk_per_trade_inr: 250, max_daily_loss_inr: 500, max_trades_per_day: 2, min_risk_reward_ratio: 2.0, max_simultaneous_positions: 1, intraday_squareoff_time_ist: "15:15", options_buying_only: true, kill_switch_active: false, kill_switch_reason: "", no_overnight_positions: true, no_averaging_down: true, no_martingale: true };
  }

  if (clean === "/api/v1/engines/health-detail" || clean === "/api/v1/trading/live-readiness") {
    return {
      status: "STATIC_DEMO",
      live_trading_enabled: false,
      locked: true,
      env: "netlify-static",
      database: { dialect: "browser-snapshot", ping_latency_ms: 0 },
      event_bus: { topics: [], subscriber_count: 0, published_count: 0, error_count: 0, last_topic: "" },
      order_recovery: { open_orders_count: 0, unknown_orders_count: 0 },
      release_gates_passed: 0,
      release_gates_total: 10,
      release_gates: [
        { gate: 1, name: "Live Backend Connected", status: "OFFLINE", passed: false, detail: "Netlify Drop serves static frontend only." },
        { gate: 2, name: "Verified Live Broker Data", status: "PENDING", passed: false, detail: "Add Angel One / Upstox keys locally." },
        { gate: 3, name: "20+ Forward Paper Trading Days", status: "PENDING", passed: false, detail: "0 / 20 days completed." },
        { gate: 10, name: "Explicit Live Approval", status: "LOCKED", passed: false, detail: "LIVE_TRADING_ENABLED=false." },
      ],
      gates: [],
    };
  }

  if (clean === "/api/v1/m11-m12/diagnostics") {
    return { timezone: "Asia/Kolkata", freshness_threshold_seconds: 15, active_data_source: "REAL_SNAPSHOT (DEC 18)", fallback_policy: "Static Netlify snapshot active — connect local FastAPI backend for live polling." };
  }

  if (clean === "/api/v1/engines/providers") {
    return {
      items: [
        { code: "ANGEL_ONE", name: "Angel One SmartAPI", pricing: "Free (₹0)", auth_method: "Client ID + MPIN + TOTP", rate_limit_summary: "~10-20 req/s", supports_native_option_chain: false, supports_native_greeks: false, recommended_free_tier: true, connection_status: "BACKEND_REQUIRED" },
        { code: "UPSTOX", name: "Upstox API", pricing: "Free standard tier", auth_method: "OAuth 2.0", rate_limit_summary: "~50 req/s", supports_native_option_chain: true, supports_native_greeks: false, recommended_free_tier: true, connection_status: "BACKEND_REQUIRED" },
        { code: "GROWW", name: "Groww API", pricing: "₹499+tax/mo", auth_method: "API Key/Secret", rate_limit_summary: "10 req/s", supports_native_option_chain: true, supports_native_greeks: true, recommended_free_tier: false, connection_status: "PAID_SUB_REQUIRED" },
      ],
    };
  }

  if (clean === "/api/v1/integrations/brokers") {
    return { items: [], security_note: "Static Netlify demo — no backend connected, zero secrets exposed." };
  }

  if (clean === "/api/v1/integrations/notifications") {
    return {
      telegram: { enabled: false, bot_token_configured: false, bot_token_masked: "", chat_id_configured: false, status: "BACKEND_REQUIRED" },
      items: [{ id: 1, channel: "DEMO", event_type: "SNAPSHOT_LOADED", severity: "INFO", title: "₹15,000 Dummy Capital Ready (Static Snapshot)", message: "Real NIFTY/BANKNIFTY/SENSEX Dec 18 close prices and 3-month NIFTY 5m index backtest loaded for Netlify preview.", status: "RECORDED", created_at: snapshot.snapshot_ist }],
    };
  }

  if (clean === "/api/v1/system/logs") {
    return { items: [{ id: 1, level: "INFO", module: "netlify-demo", message: "Running standalone snapshot mode (no FastAPI backend reachable). ₹15,000 dummy capital active. LIVE TRADING locked OFF.", metadata: {}, created_at: snapshot.snapshot_ist }] };
  }

  if (clean === "/api/v1/system/audit-logs" || clean === "/api/v1/system/settings" || clean.startsWith("/api/v1/trading/") || clean === "/api/v1/analytics/backtests") {
    return { items: [], note: "Static Netlify demo snapshot — run local FastAPI backend for full persistence." };
  }

  return { items: [], note: "Static Netlify demo fallback." };
}
