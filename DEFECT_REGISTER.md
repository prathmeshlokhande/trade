# DEFECT REGISTER — AI ALGO TRADING PRO

| ID | Severity | Module | Root Cause | Fix | Regression Test | Status |
| --- | --- | --- | --- | --- | --- | --- |
| `DEF-001` | Medium | `audit_service.py` | `write_risk_event()` lacked `resolved` keyword arg called by kill-switch reset | Added `resolved: bool = False` parameter | `test_kill_switch_activate_and_reset_flow` | **CLOSED** |
| `DEF-002` | High | `strategy_selector.py` | Referenced `sig.code` instead of `sig.strategy_code` dataclass field | Replaced all occurrences with `sig.strategy_code` | `test_m4_strategy_selector_deduplicates_families_and_explains` | **CLOSED** |
| `DEF-003` | Medium | `test_m3_to_m8.py` | Ambiguous candle placed on entry bar instead of post-entry bar | Updated fixture to bar 2 post-fill | `test_m5_backtester_ambiguous_candle_wfa_mc_overfit_corr_champion` | **CLOSED** |
| `DEF-004` | Medium | `risk_service.py` / `health_monitor.py` | Split gate reporting (6 runtime checks vs 10 release gates) | Unified into `engines/release_gates.py` | `test_m9_restart_preserves_daily_counters_and_unified_gates` | **CLOSED** |
| `DEF-005` | High | `exit_research.py` | Partial booking checked `lot_size >= 2` instead of `num_lots >= 2`, risking fractional lots | Changed to `num_lots >= 2` booking whole lots | `test_m9_partial_exit_respects_whole_lots` | **CLOSED** |
| `DEF-006` | Medium | `charges.py` | Spread & slippage always added even if executable bid/ask fills were supplied | Added `prices_include_spread_slippage` flag | `test_property_charges_non_negative_and_no_double_count` | **CLOSED** |
| `DEF-007` | Low | `ml_research.py` | `LogisticRegression` triggered SciPy `iprint` `OptimizeWarning` | Explicit `solver="liblinear"` | `test_m9_logistic_regression_converges_without_warning` | **CLOSED** |
| `DEF-008` | Medium | `strategies.py` | `OptionChainOiStrategy` & `PcrConfirmationStrategy` skipped `len(df) < self.min_bars` | Added guard returning `INSUFFICIENT_BARS` | `test_strategies_20.py` (all 20 parametrized) | **CLOSED** |
| `DEF-009` | Low | `brokers / lot sizes` | Seeded lot sizes (`75/30/20`) unverified without broker instrument master | Flagged `lot_size_verified=False`; blocked when required | `test_m9_unverified_lot_size_blocked_when_required` | **OPEN (External Creds)** |
