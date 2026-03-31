"""
Minimal TWAP Execution Strategy (最小TWAP下单样例)

Splits parent orders into child orders evenly by time (one order per 30-second slot),
priced at mid-market. Implements three order management patterns:
  - 撤单 (cancel):  cancel stale orders (price-aware timeout)
  - 追单 (chase):   TWAP shortfall accounting auto-detects gap after cancel and
                    re-places at new mid on the very next timer tick
  - 补单 (tail):    in last N seconds before min(po.end_time, 14:57), continuously
                    cancel stale orders and re-place ALL remaining at aggressive price
                    until 100% filled

Usage:
    cd D:/GTHT/execution
    D:/GTHT/optimal_execution/.venv/Scripts/python.exe twap_strategy.py --date 20251219
"""

import os
import sys
import shutil
import time as _time
import yaml
import argparse
from collections import defaultdict, deque
from datetime import datetime, timedelta
from math import ceil
from typing import Dict, List, Optional

# Monitor client — no-op when MONITOR_SERVER_URL is not set
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
try:
    from monitor.client import MonitorClient as _MonitorClient
except ImportError:
    _MonitorClient = None

# Adaptive modules — imported lazily to keep baseline path zero-overhead
try:
    from features.state_builder import StateBuilder as _StateBuilder
    from strategy.action_generator import ActionGenerator as _ActionGenerator
    from strategy.action_scorer import ActionScorer as _ActionScorer
    from models.fill_model import FillModel as _FillModel
    from models.drift_model import DriftModel as _DriftModel
except ImportError:
    _StateBuilder = _ActionGenerator = _ActionScorer = _FillModel = _DriftModel = None

# v1.2 safety modules
try:
    from execution.inventory_ledger import InventoryLedger as _InventoryLedger
    from execution.order_state_machine import OrderStateMachine as _OrderStateMachine
    from execution.safety_checks import SafetyChecks as _SafetyChecks
    from features.market_event_builder import MarketEventBuilder as _MarketEventBuilder
    from models.resting_keep_model import RestingOrderKeepModel as _RestingKeepModel
    from models.toxicity_model import ToxicityModel as _ToxicityModel
    from models.institution_policy_prior import InstitutionPolicyPrior as _InstitutionPolicyPrior
except ImportError:
    _InventoryLedger = _OrderStateMachine = _SafetyChecks = None
    _MarketEventBuilder = _RestingKeepModel = _ToxicityModel = None
    _InstitutionPolicyPrior = None

# ---------------------------------------------------------------------------
# DLL bootstrap — must happen before any hft_py import
# ---------------------------------------------------------------------------
_venv_dir = os.path.abspath(
    os.path.join(os.path.dirname(__file__), '..', 'optimal_execution', '.venv')
)
_sp = os.path.join(_venv_dir, 'Lib', 'site-packages', 'hft_py')
for _sub in ('hft_c_lib/lib/release', 'hft_bt_c_lib/lib/release'):
    _p = os.path.join(_sp, _sub)
    if os.path.exists(_p):
        os.add_dll_directory(_p)

from hft_py.strategy_class import BaseStrategy
from hft_py.strategy_api import strategy_run, strategy_get_datetime
from hft_py.md_api import md_subscribe
from hft_py.trade_api import (td_order, td_cancel_order,
    OrderTypePy, OrderSidePy, AccountTypePy, HedgeFlagPy)

# ---------------------------------------------------------------------------
# Reuse ParentOrder from optimal_execution
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'optimal_execution'))
from modules.parent_order import ParentOrder
from modules.benchmark import BenchmarkTracker


# ---------------------------------------------------------------------------
# Dict subclass for attribute-style access (matches engine callback dicts)
# ---------------------------------------------------------------------------
class _AttrDict(dict):
    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name)
    def __setattr__(self, item, value):
        self[item] = value


# ---------------------------------------------------------------------------
# Engine config builder (multi-process safe — no shared .ini file)
# ---------------------------------------------------------------------------

def build_config_dict(trading_date: datetime, parent_orders: list,
                      account_id: str, config: dict, db_path: str) -> dict:
    """Build the hft_py engine config dict for this backtest run."""
    date_str = trading_date.strftime('%Y-%m-%d')
    run_ts = datetime.now().strftime('%Y%m%d_%H%M%S')

    all_symbols = list({o['symbol'] for o in parent_orders})
    pos_entries = ', '.join(
        '{' + f'1, {account_id}, {code}, 50000000, 1' + '}'
        for code in all_symbols
    )

    cfg = {
        'runmodel': '1',
        'strategyid': f"TWAP-01-{trading_date.strftime('%Y%m%d')}",
        'strategyname': 'twap_strategy',
        'runid': f"twap_{trading_date.strftime('%Y%m%d')}_{run_ts}",
        'runname': 'twap_strategy',
        'sysAccid': 'A-01-20260215-00000001',
        'bt_start_time': f'{date_str} 08:00:00',
        'bt_end_time':   f'{date_str} 16:00:00',
        'bt_init_cash':  f'[{{1,{account_id},100000000000.00}}]',
        'bt_init_positions': f'[{pos_entries}]',
        'bt_slippage': '0.1',
        'bt_turnover_ratio': '1',
        'bt_commision_ratio': str(config.get('commission_ratio', '0.00075')),
        'bt_base_symbol': 'SH.000300',
        'bt_margin_ratio': '0.15',
        'bt_frequency': '1',
        'bt_codetable': 'SHAG,SZAG',
        'bt_disable_position_update': 'false',
        'bt_db_file_path': db_path,
        'bt_client_config_file_path': config.get(
            'bt_client_config_file_path',
            'D:/GTHT/optimal_execution/db_path/config.db'),
        'bt_match_model': '1',
        'bt_match_order_delay_ms': '100',
        'his_md_folder': config.get('his_md_folder', 'D:/hdb_data'),
    }
    print(f"[Config] config_dict built for {date_str}, db={db_path}")
    return cfg


# ---------------------------------------------------------------------------
# Main strategy
# ---------------------------------------------------------------------------

class TwapStrategy(BaseStrategy):
    """
    Minimal TWAP execution: uniform time-sliced orders at mid-price.

    Order management:
      撤单 — price-aware stale cancel (cancel_timeout_sec, extended if at best)
      追单 — implicit: TWAP shortfall redetects gap on next timer tick
      补单 — continuous tail fill in last tail_seconds before deadline
    """

    def __init__(self, config_dir: str, log_dir: str, date_str: str = '20251219',
                 config_overrides: dict = None):
        super().__init__()

        self._base_dir = os.path.dirname(os.path.realpath(sys.argv[0]))

        # ── Load YAML config ──────────────────────────────────────────────
        yaml_path = os.path.join(self._base_dir, 'config', 'strategy.yaml')
        with open(yaml_path, encoding='utf-8') as f:
            self.config: dict = yaml.safe_load(f)
        if config_overrides:
            self.config.update(config_overrides)

        # ── Trading date ──────────────────────────────────────────────────
        self.date_str = date_str
        self.trading_date = datetime.strptime(date_str, '%Y%m%d')

        # ── Versioned results directory ───────────────────────────────────
        version = self.config.get('version', 'v1.0')
        self._results_dir = os.path.join(self._base_dir, 'results', version)
        self._orders_tag = config_overrides.get('orders_tag', '') if config_overrides else ''
        self._tag_suffix = f'_{self._orders_tag}' if self._orders_tag else ''

        # ── Load parent orders ────────────────────────────────────────────
        # Lookup order (first match wins):
        #   1. results/{version}/parent_orders_{tag}_{date}.yaml  (versioned + tagged)
        #   2. results/{version}/parent_orders_{date}.yaml         (versioned)
        #   3. config/parent_orders_{date}.yaml                    (local config)
        #   4. ../optimal_execution/config/parent_orders_{date}.yaml (fallback)
        orders_tag = self._orders_tag
        _po_filename_tag = f'parent_orders_{orders_tag}_{date_str}.yaml' if orders_tag else None
        _po_filename     = f'parent_orders_{date_str}.yaml'
        _candidates = []
        if _po_filename_tag:
            _candidates.append(os.path.join(self._results_dir, _po_filename_tag))
        _candidates += [
            os.path.join(self._results_dir, _po_filename),
            os.path.join(self._base_dir, 'config', _po_filename),
            os.path.join(self._base_dir, '..', 'optimal_execution', 'config', _po_filename),
        ]
        po_yaml_path = next((p for p in _candidates if os.path.exists(p)), None)
        if po_yaml_path is None:
            raise FileNotFoundError(
                f"Parent orders not found for {date_str}. Tried:\n" +
                "\n".join(f"  {p}" for p in _candidates)
            )
        print(f"[Init] Loading parent orders from: {po_yaml_path}")
        with open(po_yaml_path, encoding='utf-8') as f:
            po_data = yaml.safe_load(f)

        self.parent_orders: Dict[str, ParentOrder] = {}
        self.orders_by_symbol: Dict[str, List[str]] = defaultdict(list)  # symbol → [oid]
        for raw in po_data['parent_orders']:
            symbol = raw['symbol']
            side   = int(raw['side'])
            total  = int(raw['total_volume'])
            st = datetime.strptime(f"{date_str} {raw['start_time']}", '%Y%m%d %H:%M:%S')
            et = datetime.strptime(f"{date_str} {raw['end_time']}",   '%Y%m%d %H:%M:%S')
            oid = raw.get('order_id', f"{symbol}_{side}_{raw['start_time']}")
            po = ParentOrder(symbol=symbol, side=side, total_volume=total,
                             start_time=st, end_time=et, order_id=oid)
            self.parent_orders[oid] = po
            self.orders_by_symbol[symbol].append(oid)

        all_symbols = sorted(self.orders_by_symbol.keys())
        print(f"[Init] {len(self.parent_orders)} parent orders, {len(all_symbols)} symbols")

        # ── Monitor client ────────────────────────────────────────────────
        version = self.config.get('version', 'v1.0')
        _orders_tag_init = self._orders_tag
        try:
            self._monitor = _MonitorClient() if _MonitorClient is not None else None
            if self._monitor is not None:
                self._monitor.task_started(
                    pid=os.getpid(),
                    trade_date=self.date_str,
                    version=version,
                    template_name='twap_strategy',
                    total_orders=len(self.parent_orders),
                    orders_tag=_orders_tag_init or None,
                )
        except Exception as _me:
            print(f"[Monitor] init error (non-fatal): {_me}")
            self._monitor = None

        # ── Per-process DB isolation ──────────────────────────────────────
        template_db = os.path.join(
            self._base_dir, '..', 'optimal_execution', 'db_path', 'template_db', 'test.db'
        )
        db_dir = os.path.join(self._base_dir, 'db_path')
        os.makedirs(db_dir, exist_ok=True)
        ts = int(_time.time() * 1000)
        unique_db = os.path.join(db_dir, f'test_{date_str}_{os.getpid()}_{ts}.db')
        shutil.copy2(template_db, unique_db)
        self._temp_db_path = unique_db

        # ── Engine init ───────────────────────────────────────────────────
        account_id = str(int(self.config.get('account_id', 77869)))
        self.account_id = account_id
        self.aug_cons = 10000

        po_list = [{'symbol': po.symbol} for po in self.parent_orders.values()]
        cfg_dict = build_config_dict(self.trading_date, po_list,
                                     account_id, self.config, unique_db)
        self.init(config_dir, log_dir, cfg_dict)

        # ── Order tracking state ──────────────────────────────────────────
        self._cl_order_id = 1
        self.pending_orders: Dict[str, dict] = {}        # cl_id → order metadata
        self.pending_filled: Dict[str, int]  = {}        # cl_id → confirmed fill so far
        self.active_pending_by_parent: Dict[str, set] = defaultdict(set)  # oid → {cl_id}
        self.cl_to_order_id: Dict[str, str]  = {}        # cl_id → engine order_id
        self.order_id_to_cl: Dict[str, str]  = {}        # engine order_id → cl_id
        self.latest_tick: Dict[str, dict]    = {}        # symbol → tick snapshot
        self._trade_buffer: Dict[str, deque] = {}        # symbol → rolling 30s trade list
        self.trade_log: List[dict]           = []
        self.child_order_final_status: Dict[str, str] = {}  # cl_id → final fill_status

        # ── Config caches (hot path) ──────────────────────────────────────
        self._slot_sec   = float(self.config.get('slot_interval_sec', 30))
        self._cancel_sec = float(self.config.get('cancel_timeout_sec', 45))
        self._cancel_ext = float(self.config.get('cancel_max_extend', 2.0))
        self._tail_sec   = float(self.config.get('tail_seconds', 180))
        self._tail_cxl   = float(self.config.get('tail_cancel_sec', 10))
        self._tail_tick  = int(self.config.get('tail_tick_offset', 3))
        self._max_child  = int(self.config.get('max_child_vol', 10000))
        self._hb_sec     = float(self.config.get('heartbeat_interval_sec', 60))

        # ── Trading hour boundaries ────────────────────────────────────────
        d = self.trading_date
        self._morning_start  = d.replace(hour=9,  minute=30, second=0, microsecond=0)
        self._morning_end    = d.replace(hour=11, minute=30, second=0, microsecond=0)
        self._afternoon_start= d.replace(hour=13, minute=0,  second=0, microsecond=0)
        self._afternoon_end  = d.replace(hour=15, minute=0,  second=0, microsecond=0)
        self._market_close   = d.replace(hour=14, minute=57, second=0, microsecond=0)

        # ── TWAP/VWAP benchmark trackers ─────────────────────────────────
        self.benchmarks: Dict[str, BenchmarkTracker] = {
            oid: BenchmarkTracker() for oid in self.parent_orders
        }
        self.prev_cum_volume: Dict[str, int] = {}  # symbol → last seen cumulative vol

        # ── Heartbeat state ────────────────────────────────────────────────
        self._last_heartbeat: Optional[datetime] = None

        # ── Adaptive mode (003-adaptive-twap-v1 / 004-adaptive-twap-v12) ────
        _adap_cfg = self.config.get('adaptive', {})
        self._adaptive: bool = bool(_adap_cfg.get('enabled', False))
        self._pending_decisions: Dict[str, tuple] = {}  # oid → (po, state, shortfall)
        self._market_event_builder = None  # set in adaptive init if available

        # v1.2 ledger/state machine (always created if adaptive, alongside parent orders)
        self._ledgers: Dict[str, '_InventoryLedger'] = {}
        self._state_machine: Optional['_OrderStateMachine'] = None
        self._pending_reprice: Dict[str, dict] = {}  # oid -> pending reprice metadata
        self._fill_tracker: Dict[str, deque] = defaultdict(deque)

        if self._adaptive:
            if _StateBuilder is None:
                print("[Adaptive] WARNING: adaptive modules not importable — falling back to baseline")
                self._adaptive = False
            else:
                self._state_builder   = _StateBuilder()
                self._action_generator = _ActionGenerator()
                _fill_path  = os.path.join(self._base_dir,
                                           _adap_cfg.get('fill_model_path',  'models/fill_model_v1.1.pkl'))
                _drift_path = os.path.join(self._base_dir,
                                           _adap_cfg.get('drift_model_path', 'models/drift_model_v1.1.pkl'))
                _fill_model  = _FillModel(_fill_path)
                _drift_model = _DriftModel(_drift_path)
                if not _fill_model.is_loaded:
                    print("[Adaptive] WARNING: FillModel not loaded, using fallback")
                if not _drift_model.is_loaded:
                    print("[Adaptive] WARNING: DriftModel not loaded, using fallback")

                # v1.2: load RestingKeepModel and ToxicityModel
                _keep_model  = None
                _tox_model   = None
                if _RestingKeepModel is not None:
                    _keep_path = os.path.join(
                        self._base_dir,
                        _adap_cfg.get('resting_keep_model_path', 'models/resting_keep_model_v1.2.pkl'))
                    _keep_model = _RestingKeepModel(_keep_path)
                    if not _keep_model.is_loaded:
                        print("[Adaptive] WARNING: RestingKeepModel not loaded, using fallback")
                    else:
                        print(f"[Adaptive] RestingKeepModel loaded from {_keep_path}")
                if _ToxicityModel is not None:
                    _tox_path = os.path.join(
                        self._base_dir,
                        _adap_cfg.get('toxicity_model_path', 'models/toxicity_model_v1.2.pkl'))
                    _tox_model = _ToxicityModel(_tox_path)
                    if not _tox_model.is_loaded:
                        print("[Adaptive] WARNING: ToxicityModel not loaded, using fallback")
                    else:
                        print(f"[Adaptive] ToxicityModel loaded from {_tox_path}")

                _inst_prior = None
                if _InstitutionPolicyPrior is not None:
                    _inst_path = os.path.join(
                        self._base_dir,
                        _adap_cfg.get('institution_policy_model_path', 'models/institution_policy_prior_v1.3.pkl'))
                    _inst_prior = _InstitutionPolicyPrior(_inst_path)
                    if not _inst_prior.is_loaded:
                        print("[Adaptive] WARNING: InstitutionPolicyPrior not loaded, using neutral prior")
                    else:
                        print(f"[Adaptive] InstitutionPolicyPrior loaded from {_inst_path}")

                self._scorer = _ActionScorer(
                    _adap_cfg, _fill_model, _drift_model,
                    resting_keep_model=_keep_model,
                    toxicity_model=_tox_model,
                    institution_policy_prior=_inst_prior,
                )
                _log_enabled = bool(_adap_cfg.get('decision_log_enabled', True))
                if _log_enabled:
                    _log_path = os.path.join(
                        self._results_dir,
                        f'decision_log{self._tag_suffix}_{self.date_str}.jsonl'
                    )
                    self._scorer.set_log_path(_log_path)
                print(f"[Adaptive] mode enabled (fill_loaded={_fill_model.is_loaded} "
                      f"drift_loaded={_drift_model.is_loaded})")

                # v1.2: create InventoryLedger per parent order + shared OrderStateMachine
                if _InventoryLedger is not None:
                    self._ledgers = {
                        oid: _InventoryLedger(oid, po.total_volume)
                        for oid, po in self.parent_orders.items()
                    }
                    self._state_machine = _OrderStateMachine()
                    print(f"[Adaptive] v1.2 Ledger+StateMachine initialised for "
                          f"{len(self._ledgers)} parent orders")

                # v1.2: MarketEventBuilder for order-flow features
                if _MarketEventBuilder is not None:
                    self._market_event_builder = _MarketEventBuilder(self.trading_date)
                else:
                    self._market_event_builder = None

        # ── Subscriptions & timer ─────────────────────────────────────────
        # Split SH / SZ tick subscriptions into separate calls (avoids batch-size limit).
        # Subscribe .zc and .zw for all symbols — required by bt_match_model=1
        # for correct SZ order matching in the backtest engine.
        sh_syms = [s for s in all_symbols if s.startswith('SH.')]
        sz_syms = [s for s in all_symbols if s.startswith('SZ.')]
        if sh_syms:
            md_subscribe([f'{s}.tick' for s in sh_syms])
        if sz_syms:
            md_subscribe([f'{s}.tick' for s in sz_syms])
        # .zc and .zw for ALL symbols (required by bt_match_model=1)
        md_subscribe([f'{s}.zc' for s in all_symbols])
        md_subscribe([f'{s}.zw' for s in all_symbols])
        timer_ms = int(self.config.get('timer_interval_ms', 3000))
        self.set_timer(timer_ms)
        print(f"[Init] Subscribed SH={len(sh_syms)} SZ={len(sz_syms)} symbols (.tick + .zc + .zw), timer={timer_ms}ms")

    # =========================================================================
    # Helpers
    # =========================================================================

    @property
    def now(self) -> datetime:
        """Convert strategy_get_datetime() output to a proper datetime."""
        current_date, current_time = strategy_get_datetime()
        year  = int(current_date / 10000)
        month = int(current_date / 100) % 100
        day   = current_date % 100
        hour  = int(current_time / 10000000)
        minute= int(current_time / 100000) % 100
        second= int(current_time / 1000) % 100
        us    = int(current_time % 1000) * 1000
        return datetime(year, month, day, hour, minute, second, us)

    def _in_trading_hours(self, now: datetime) -> bool:
        """True during 09:30–11:30 and 13:00–15:00."""
        if self._morning_start <= now <= self._morning_end:
            return True
        if self._afternoon_start <= now <= self._afternoon_end:
            return True
        return False

    def _is_tail_phase(self, po: ParentOrder, now: datetime) -> bool:
        """Enter tail phase when now >= min(po.end_time, 14:57) - tail_seconds."""
        window_end = min(po.end_time, self._market_close)
        tail_start = window_end - timedelta(seconds=self._tail_sec)
        return now >= tail_start

    def _active_pending_volume(self, oid: str) -> int:
        """Sum of volume in all active (unfilled) child orders for this parent."""
        total = 0
        for cl_id in list(self.active_pending_by_parent.get(oid, set())):
            info = self.pending_orders.get(cl_id)
            if info and info.get('active', True):
                filled = self.pending_filled.get(cl_id, 0)
                total += max(0, info['volume'] - filled)
        return total

    def _record_fill(self, parent_order_id: str, timestamp: float, qty: int) -> None:
        """Track recent fills per parent order for live progress features."""
        qty = int(qty)
        if qty <= 0 or not parent_order_id:
            return
        fills = self._fill_tracker[parent_order_id]
        fills.append((float(timestamp), qty))
        self._evict_old_fills(parent_order_id, float(timestamp), 10.0)

    def _evict_old_fills(self, parent_order_id: str, now_ts: float, window_sec: float) -> None:
        fills = self._fill_tracker.get(parent_order_id)
        if not fills:
            return
        afternoon_start_ts = self._afternoon_start.timestamp()
        if now_ts >= afternoon_start_ts:
            while fills and fills[0][0] < afternoon_start_ts:
                fills.popleft()
        cutoff = now_ts - window_sec
        while fills and fills[0][0] <= cutoff:
            fills.popleft()
        if not fills:
            self._fill_tracker.pop(parent_order_id, None)

    def _get_recent_fill_qty(self, parent_order_id: str, now: float, window_sec: float = 10.0) -> int:
        """Return trailing-window fill quantity in (now - window_sec, now]."""
        self._evict_old_fills(parent_order_id, float(now), float(window_sec))
        fills = self._fill_tracker.get(parent_order_id)
        if not fills:
            return 0
        cutoff = float(now) - float(window_sec)
        return int(sum(qty for ts, qty in fills if cutoff < ts <= float(now)))

    def _emit_pending_reprice_log(self, entry: dict) -> None:
        scorer = getattr(self, '_scorer', None)
        if scorer is None:
            return
        try:
            scorer._emit_log(entry)
        except Exception:
            pass

    def _drop_pending_reprice(self, oid: str, now: datetime, reason: str) -> None:
        pending = self._pending_reprice.pop(oid, None)
        if not pending:
            return
        self._emit_pending_reprice_log({
            'log_type': 'pending_reprice_dropped',
            'ts': now.isoformat(timespec='milliseconds'),
            'trade_date': self.date_str,
            'parent_order_id': oid,
            'symbol': pending.get('symbol'),
            'drop_reason': reason,
            'original_action_type': pending.get('action_type'),
            'original_target_qty': int(pending.get('target_qty', 0)),
            'cancel_cl_id': pending.get('cancel_cl_id'),
        })

    def _get_mid(self, symbol: str, po: ParentOrder) -> Optional[int]:
        """Return mid price as raw int (×10000). None if no tick available."""
        tick = self.latest_tick.get(symbol)
        if tick is None:
            return None
        bid1 = tick['bid_price'][0] if len(tick.get('bid_price', [])) > 0 else 0
        ask1 = tick['ask_price'][0] if len(tick.get('ask_price', [])) > 0 else 0
        if bid1 <= 0 or ask1 <= 0:
            return None
        mid = int((bid1 + ask1) / 2)
        # Round to tick (1 tick = 100 raw = 0.01 yuan)
        mid = round(mid / 100) * 100
        return mid

    def _get_aggressive_price(self, symbol: str, side: int) -> Optional[int]:
        """
        Aggressive fill price that crosses the spread:
          buy:  ask1 + tail_tick_offset * 100  (guarantees fill)
          sell: bid1 - tail_tick_offset * 100
        """
        tick = self.latest_tick.get(symbol)
        if tick is None:
            return None
        bid1 = tick['bid_price'][0] if len(tick.get('bid_price', [])) > 0 else 0
        ask1 = tick['ask_price'][0] if len(tick.get('ask_price', [])) > 0 else 0
        offset = self._tail_tick * 100
        if side == 1:
            if ask1 <= 0:
                return None
            return ask1 + offset
        else:
            if bid1 <= 0:
                return None
            return max(bid1 - offset, 100)  # floor at 1 fen

    def _round_volume(self, vol: int, lot: int) -> int:
        """Floor to nearest lot size (100 or 200)."""
        return (vol // lot) * lot

    # =========================================================================
    # Callbacks: tick data
    # =========================================================================

    def on_security_tick(self, tick_data, user_data):
        try:
            symbol = tick_data['symbol']
            if isinstance(symbol, bytes):
                symbol = symbol.decode('utf-8')

            # Incremental volume for VWAP
            cum_vol = int(tick_data.get('volume', 0))
            inc_vol = max(0, cum_vol - self.prev_cum_volume.get(symbol, 0))
            self.prev_cum_volume[symbol] = cum_vol

            self.latest_tick[symbol] = dict(tick_data)

            # Update TWAP/VWAP benchmarks for all parent orders on this symbol
            bid1 = tick_data['bid_price'][0] if len(tick_data.get('bid_price', [])) > 0 else 0
            ask1 = tick_data['ask_price'][0] if len(tick_data.get('ask_price', [])) > 0 else 0
            mid  = (bid1 + ask1) / 2.0 if bid1 > 0 and ask1 > 0 else 0.0
            match_price = tick_data.get('match', 0)

            now = self.now
            for oid in self.orders_by_symbol.get(symbol, ()):
                if self.parent_orders[oid].is_in_window(now):
                    self.benchmarks[oid].update(mid, match_price, inc_vol)

        except Exception as e:
            print(f"[ERROR on_security_tick] {e}")
            import traceback; traceback.print_exc()

    # =========================================================================
    # Step-trade feed: populate rolling trade buffer for StateBuilder
    # =========================================================================

    def on_t2t_tick(self, tick_data, user_data):
        """Consume .zc/.zw records for trade buffer and v1.2 order-flow features.

        Field layout (bt_match_model=1, hft_py downgraded):
          type==49 (ASCII '1'): step trade 逐笔成交
          type==48 (ASCII '0'): step order 逐笔委托  — v1.2: routed to MarketEventBuilder

        SH 成交: trade_flag  66='B' aggr-buy, 83='S' aggr-sell, 78='N' auction/unknown
        SZ 成交: trade_flag  70='F' normal trade, 52='4' cancel → route to sz_cancel buffer
                 bid_no != 0 → aggr buy  (C++ is_buy_order() convention)
        """
        try:
            # ── type decode ──────────────────────────────────────────────────
            ttype = tick_data.get('type', 49)
            if isinstance(ttype, bytes):
                ttype = ttype[0] if ttype else 49
            else:
                ttype = int(ttype)

            symbol_raw = tick_data.get('symbol', b'')
            symbol = (symbol_raw.decode('utf-8')
                      if isinstance(symbol_raw, bytes) else str(symbol_raw))

            # ── v1.2: route type==48 to MarketEventBuilder ───────────────────
            if ttype == 48:
                if self._market_event_builder is not None:
                    self._market_event_builder.on_step_order(symbol, tick_data)
                return

            # ── type==49: 成交 — check SZ cancel ─────────────────────────────
            if ttype != 49:
                return

            if symbol.startswith('SZ.'):
                tf_raw = tick_data.get('trade_flag', 0)
                if isinstance(tf_raw, bytes):
                    tf_char = chr(tf_raw[0]) if tf_raw else ''
                else:
                    tf_char = chr(int(tf_raw)) if isinstance(tf_raw, int) else str(tf_raw).strip()
                if tf_char == '4':
                    # SZ cancel record — route to cancel buffer, skip trade buffer
                    if self._market_event_builder is not None:
                        self._market_event_builder.on_sz_cancel(symbol, tick_data)
                    return

            # ── v1.2: also route normal trades to MarketEventBuilder ─────────
            if self._market_event_builder is not None:
                self._market_event_builder.on_step_trade(symbol, tick_data)

            qty = int(tick_data.get('qty', 0))
            if qty <= 0:
                return

            # ── direction ─────────────────────────────────────────────────────
            if symbol.startswith('SH.'):
                bs_raw = tick_data.get('trade_flag', 78)
                if isinstance(bs_raw, bytes):
                    bs_char = chr(bs_raw[0]) if bs_raw else 'N'
                else:
                    bs_char = chr(int(bs_raw)) if isinstance(bs_raw, int) else str(bs_raw).strip()
                if bs_char == 'B':
                    direction = 1
                elif bs_char == 'S':
                    direction = -1
                else:
                    direction = 0   # auction / unknown

            elif symbol.startswith('SZ.'):
                tf_raw = tick_data.get('trade_flag', 0)
                if isinstance(tf_raw, bytes):
                    tf_char = chr(tf_raw[0]) if tf_raw else ''
                else:
                    tf_char = chr(int(tf_raw)) if isinstance(tf_raw, int) else str(tf_raw).strip()
                if tf_char == '4':   # cancel record — skip
                    return
                if tf_char != 'F':   # unknown type — skip
                    return
                bid_no = int(tick_data.get('bid_no', 0))
                direction = 1 if bid_no != 0 else -1   # C++ is_buy_order() convention
            else:
                return

            # ── convert data_time (hhmmssmmm int) to datetime ─────────────────
            dt_int = int(tick_data.get('data_time', 0))
            hh = dt_int // 10_000_000
            mm = (dt_int //    100_000) % 100
            ss = (dt_int //      1_000) % 100
            ms = dt_int % 1_000
            trade_dt = self.trading_date.replace(
                hour=hh, minute=mm, second=ss, microsecond=ms * 1000)

            # ── append to rolling buffer and prune >30s ───────────────────────
            price_raw = int(tick_data.get('price', 0))
            buf = self._trade_buffer.setdefault(symbol, deque())
            buf.append({
                'trade_time': trade_dt,
                'price':      price_raw / self.aug_cons,
                'volume':     qty,
                'direction':  direction,
            })
            cutoff = trade_dt - timedelta(seconds=30)
            while buf and buf[0]['trade_time'] < cutoff:
                buf.popleft()

        except Exception as e:
            print(f"[ERROR on_t2t_tick] {e}")

    # =========================================================================
    # Timer: main execution loop
    # =========================================================================

    def on_timer(self, timer_id, user_data):
        try:
            now = self.now

            # ── HeartBeat ─────────────────────────────────────────────────
            if (self._last_heartbeat is None
                    or (now - self._last_heartbeat).total_seconds() >= self._hb_sec):
                completed = sum(
                    1 for po in self.parent_orders.values()
                    if po.is_complete or po.remaining_volume() <= 0
                )
                pending = sum(len(v) for v in self.active_pending_by_parent.values())
                total_filled = sum(po.filled_volume for po in self.parent_orders.values())
                total_vol    = sum(po.total_volume   for po in self.parent_orders.values())
                print(
                    f"[HeartBeat] {now:%H:%M:%S} "
                    f"completed={completed}/{len(self.parent_orders)} "
                    f"pending={pending} "
                    f"filled={total_filled}/{total_vol} "
                    f"trades={len(self.trade_log)}"
                )
                self._last_heartbeat = now
                try:
                    if getattr(self, '_monitor', None) is not None:
                        self._monitor.heartbeat(
                            completed_orders=completed,
                            total_orders=len(self.parent_orders),
                            strategy_time=now.strftime('%Y-%m-%dT%H:%M:%S.%f'),
                            pending_child_orders=pending,
                            total_filled_volume=total_filled,
                            total_volume=total_vol,
                            trade_count=len(self.trade_log),
                        )
                except Exception as _me:
                    pass

            # ── Guard: only act during trading hours ──────────────────────
            if not self._in_trading_hours(now):
                return

            # ── Collect and batch-submit ───────────────────────────────────
            submissions, cancellations = self._execute_strategy(now)

            try:
                if submissions:
                    td_order(self.account_id, AccountTypePy.AccountType_Stock,
                             submissions, is_async=True)
                if cancellations:
                    td_cancel_order(self.account_id, AccountTypePy.AccountType_Stock,
                                    cancellations, is_async=True)
            except Exception as e:
                print(f"[ERROR batch submit/cancel] {e}")

        except Exception as e:
            print(f"[ERROR on_timer] {e}")
            import traceback; traceback.print_exc()

    def _execute_strategy(self, now: datetime):
        """Collect submissions + cancellations across all parent orders."""
        submissions  = []
        cancellations = []
        self._pending_decisions.clear()

        # Pre-build per-symbol caches for this timer tick (B1, B2)
        _tick_trades: dict = {}
        _tick_order_events: dict = {}
        if self._adaptive:
            for _po in self.parent_orders.values():
                if not _po.is_complete and _po.is_in_window(now):
                    sym = _po.symbol
                    if sym not in _tick_trades:
                        _tick_trades[sym] = list(self._trade_buffer.get(sym, []))
            if self._market_event_builder is not None:
                for sym in _tick_trades:
                    _tick_order_events[sym] = self._market_event_builder.get_order_events(sym, now)

        for oid, po in self.parent_orders.items():
            try:
                if po.is_complete or not po.is_in_window(now):
                    continue

                if self._is_tail_phase(po, now):
                    cancels, order = self._process_tail_fill(oid, po, now)
                else:
                    cancels, order = self._process_twap_slot(oid, po, now, _tick_trades, _tick_order_events)

                cancellations.extend(cancels)
                if order is not None:
                    submissions.append(order)  # type: ignore[arg-type]

            except Exception as e:
                print(f"[ERROR process {oid}] {e}")
                import traceback; traceback.print_exc()

        # ── Adaptive: batch-score and submit all pending decisions ────────
        if self._adaptive and self._pending_decisions:
            try:
                _adap_cfg = self.config.get('adaptive', {})
                orders_batch = []
                for oid, (po, state, vol) in self._pending_decisions.items():
                    ledger = self._ledgers.get(oid)
                    blocked = {}
                    # v1.2: use generate_unified if ledger+state_machine available
                    if ledger is not None and self._state_machine is not None:
                        cands = self._action_generator.generate_unified(
                            state, po, ledger, self._state_machine, _adap_cfg)
                        # Apply SafetyChecks filter
                        if _SafetyChecks is not None:
                            lot = po.lot_size()
                            cands, blocked = _SafetyChecks.filter_actions(
                                cands, ledger, self._state_machine,
                                oid, lot)
                        ledger_summary = ledger.summary()
                    else:
                        cands = self._action_generator.generate(state, po, vol, _adap_cfg)
                        ledger_summary = {}
                    orders_batch.append((oid, po, state, cands, ledger_summary, blocked))

                scored = self._scorer.score_and_select_batch(orders_batch, now=now)
                for oid, action, score_details in scored:
                    if action is None:
                        continue
                    po = self.parent_orders.get(oid)
                    if po is None:
                        continue
                    if (
                        oid in self._pending_reprice
                        and getattr(action, 'action_type', '') in ('CANCEL_AND_REPRICE_PASSIVE', 'CANCEL_AND_CROSS')
                    ):
                        self._drop_pending_reprice(oid, now, 'superseded_by_new_action')
                    prior_info = score_details.get('prior_info', {}) if isinstance(score_details, dict) else {}
                    if getattr(action, 'order_qty', 0) > 0:
                        size_ratio = float(prior_info.get('size_prior_ratio', 0.0))
                        if size_ratio > 0.0:
                            bounded_ratio = max(0.75, min(1.50, size_ratio))
                            action.order_qty = int(round(action.order_qty * bounded_ratio))
                    # Dispatch via _execute_action (v1.2) or direct placement (v1.1)
                    ledger = self._ledgers.get(oid)
                    if ledger is not None and self._state_machine is not None:
                        order, extra_cancels = self._execute_action(oid, po, action, ledger, now)
                        cancellations.extend(extra_cancels)
                        if order is not None:
                            submissions.append(order)
                    else:
                        price_int = int(round(action.order_price * 10000))
                        submissions.append(
                            self._prepare_child_order(oid, po, action.order_qty, price_int, now)
                        )
            except Exception as e:
                print(f"[ERROR adaptive batch score] {e}")
                import traceback; traceback.print_exc()

        return submissions, cancellations

    # =========================================================================
    # v1.2 Action execution dispatcher
    # =========================================================================

    def _execute_action(self, oid: str, po, action, ledger, now: datetime):
        """
        Dispatch chosen action to API calls. Returns (order_or_None, cancels_list).
        Handles WAIT, KEEP_EXISTING, CANCEL_EXISTING, CANCEL_AND_REPRICE_*, PLACE_*.
        """
        atype = action.action_type

        if atype in ('WAIT', 'KEEP_EXISTING'):
            return None, []

        if atype == 'CANCEL_EXISTING':
            cancel_cl_id = action.cancel_target_cl_id
            if cancel_cl_id:
                order_id = self.cl_to_order_id.get(cancel_cl_id)
                info = self.pending_orders.get(cancel_cl_id, {})
                if order_id and info.get('active', False):
                    info['active'] = False
                    self.active_pending_by_parent[oid].discard(cancel_cl_id)
                    if ledger is not None:
                        try:
                            ledger.on_cancel_requested(cancel_cl_id)
                        except Exception:
                            pass
                    if self._state_machine is not None:
                        try:
                            self._state_machine.request_cancel(cancel_cl_id, now)
                        except Exception:
                            pass
                    return None, [order_id]
            return None, []

        if atype in ('CANCEL_AND_REPRICE_PASSIVE', 'CANCEL_AND_CROSS'):
            if oid in self._pending_reprice:
                self._drop_pending_reprice(oid, now, 'superseded_by_new_action')
            cancel_cl_id = action.cancel_target_cl_id
            cancels = []
            if cancel_cl_id:
                order_id = self.cl_to_order_id.get(cancel_cl_id)
                info = self.pending_orders.get(cancel_cl_id, {})
                if order_id and info.get('active', False):
                    info['active'] = False
                    self.active_pending_by_parent[oid].discard(cancel_cl_id)
                    if ledger is not None:
                        try:
                            ledger.on_cancel_requested(cancel_cl_id)
                        except Exception:
                            pass
                    if self._state_machine is not None:
                        try:
                            self._state_machine.request_cancel(cancel_cl_id, now)
                        except Exception:
                            pass
                    cancels.append(order_id)
            # Queue re-place for next slot (cancel must confirm first)
            self._pending_reprice[oid] = {
                'action': action,
                'action_type': atype,
                'target_qty': int(getattr(action, 'order_qty', 0)),
                'target_price': float(getattr(action, 'order_price', 0.0)),
                'cancel_cl_id': cancel_cl_id,
                'created_ts': now,
                'symbol': po.symbol,
            }
            self._emit_pending_reprice_log({
                'log_type': 'pending_reprice_created',
                'ts': now.isoformat(timespec='milliseconds'),
                'trade_date': self.date_str,
                'parent_order_id': oid,
                'symbol': po.symbol,
                'action_type': atype,
                'target_qty': int(getattr(action, 'order_qty', 0)),
                'target_price': round(float(getattr(action, 'order_price', 0.0)), 4),
                'cancel_cl_id': cancel_cl_id,
            })
            return None, cancels

        # PLACE_* actions
        lot = po.lot_size()
        qty = action.order_qty
        if _SafetyChecks is not None and ledger is not None:
            qty = _SafetyChecks.clip_order_qty(qty, ledger, lot)
            if not _SafetyChecks.pre_submission_check(qty, ledger, lot):
                return None, []
        if qty < lot:
            return None, []

        price_int = int(round(action.order_price * 10000))
        return self._prepare_child_order(oid, po, qty, price_int, now), []

    # =========================================================================
    # TWAP slot logic (normal phase)
    # =========================================================================

    def _process_twap_slot(self, oid: str, po: ParentOrder,
                           now: datetime, tick_trades: dict = None,
                           tick_order_events: dict = None):
        """
        Cancel stale orders (撤单), then place new order if TWAP target not met (追单).
        Returns (cancellations, order_or_None).
        """
        # 0. Execute queued reprice after cancel confirmation
        pending_reprice = self._pending_reprice.get(oid)
        ledger = self._ledgers.get(oid)
        if pending_reprice is not None and ledger is not None and ledger.cancel_pending_qty <= 0:
            lot = po.lot_size()
            action = pending_reprice.get('action')
            qty = int(getattr(action, 'order_qty', 0))
            if _SafetyChecks is not None:
                qty = _SafetyChecks.clip_order_qty(qty, ledger, lot)
            if qty >= lot:
                price = int(round(float(getattr(action, 'order_price', 0.0)) * 10000))
                order = self._prepare_child_order(oid, po, qty, price, now)
                self._pending_reprice.pop(oid, None)
                if order is not None:
                    created_ts = pending_reprice.get('created_ts')
                    latency_ms = 0.0
                    if isinstance(created_ts, datetime):
                        latency_ms = max(0.0, (now - created_ts).total_seconds() * 1000.0)
                    self._emit_pending_reprice_log({
                        'log_type': 'pending_reprice_executed',
                        'ts': now.isoformat(timespec='milliseconds'),
                        'trade_date': self.date_str,
                        'parent_order_id': oid,
                        'symbol': po.symbol,
                        'actual_qty': int(qty),
                        'actual_price': round(float(price / 10000.0), 4),
                        'latency_ms': round(float(latency_ms), 3),
                        'cancel_cl_id': pending_reprice.get('cancel_cl_id'),
                    })
                    return [], order
            else:
                self._drop_pending_reprice(oid, now, 'qty_below_lot')
        elif pending_reprice is not None and ledger is not None:
            cancel_cl_id = pending_reprice.get('cancel_cl_id')
            cancel_info = self.pending_orders.get(cancel_cl_id or '', {})
            cancel_submit_ts = cancel_info.get('submit_time')
            if isinstance(cancel_submit_ts, datetime):
                waited_sec = (now - cancel_submit_ts).total_seconds()
                if waited_sec >= self._cancel_sec * self._cancel_ext:
                    self._drop_pending_reprice(oid, now, 'cancel_not_confirmed')
            elif ledger.available_to_send_qty <= 0 and ledger.cancel_pending_qty <= 0:
                self._drop_pending_reprice(oid, now, 'available_qty_exhausted')
            if oid in self._pending_reprice:
                return [], None

        # 1. Cancel stale orders (撤单) — price-aware
        cancels = self._collect_stale_cancels(oid, po, now,
                                              timeout_sec=self._cancel_sec,
                                              extend=self._cancel_ext,
                                              force=False)

        # 2. Compute TWAP shortfall
        total_slots = max(1, ceil(po.trading_seconds() / self._slot_sec))
        vol_per_slot = po.total_volume / total_slots

        elapsed_sec = po.elapsed_trading_seconds(now)
        current_slot = int(elapsed_sec / self._slot_sec)  # 0-indexed

        # Volume that should be covered by end of current slot
        target_vol = min(vol_per_slot * (current_slot + 1), po.total_volume)
        confirmed  = po.filled_volume + self._active_pending_volume(oid)
        shortfall  = int(target_vol - confirmed)

        lot = po.lot_size()
        shortfall = self._round_volume(shortfall, lot)
        if shortfall < lot:
            return cancels, None

        # Cap per-order volume
        vol = min(shortfall, self._max_child)
        vol = self._round_volume(vol, lot)
        if vol < lot:
            return cancels, None

        # 3a. Adaptive path: stash state for batch scoring in _execute_strategy
        if self._adaptive:
            _adap_cfg = self.config.get('adaptive', {})
            active_pending = self._active_pending_volume(oid)
            recent_trades = tick_trades.get(po.symbol) if tick_trades is not None else None
            if recent_trades is None:
                recent_trades = list(self._trade_buffer.get(po.symbol, []))
            # v1.2: pass ledger, state_machine, and order events to StateBuilder
            ledger = self._ledgers.get(oid)
            order_events = (tick_order_events.get(po.symbol)
                            if tick_order_events else None)
            if order_events is None and self._market_event_builder is not None:
                order_events = self._market_event_builder.get_order_events(po.symbol, now)
            state = self._state_builder.build(
                po, now, self.latest_tick, active_pending, recent_trades, self.trading_date,
                ledger=ledger,
                state_machine=self._state_machine,
                recent_orders=order_events,
                recent_fill_qty_10s=self._get_recent_fill_qty(oid, now.timestamp(), 10.0),
            )
            if state is None:
                # Fallback to mid when tick unavailable
                price = self._get_mid(po.symbol, po)
                if price is None:
                    return cancels, None
                return cancels, self._prepare_child_order(oid, po, vol, price, now)
            try:
                from strategy.execution_mode import classify_execution_mode
                state.update(classify_execution_mode(state, _adap_cfg))
            except Exception:
                pass
            self._pending_decisions[oid] = (po, state, vol)
            return cancels, None   # actual order emitted in batch

        # 3b. Baseline path: price at mid (追单)
        price = self._get_mid(po.symbol, po)
        if price is None:
            return cancels, None

        order = self._prepare_child_order(oid, po, vol, price, now)
        return cancels, order

    # =========================================================================
    # Tail fill logic (补单)
    # =========================================================================

    def _process_tail_fill(self, oid: str, po: ParentOrder,
                           now: datetime):
        """
        Continuous tail fill: cancel stale orders quickly, then re-place ALL
        remaining volume at aggressive price until 100% filled.
        Returns (cancellations, order_or_None).
        """
        remaining = po.total_volume - po.filled_volume
        if remaining <= 0:
            po.is_complete = True
            return [], None

        # 1. Cancel stale tail orders (short timeout, no price extension)
        cancels = self._collect_stale_cancels(oid, po, now,
                                              timeout_sec=self._tail_cxl,
                                              extend=1.0,
                                              force=True)

        # 2. Place only the gap not yet covered by active pending orders
        pending_vol = self._active_pending_volume(oid)
        if pending_vol >= remaining:
            return cancels, None

        # 3. Place only the uncovered gap at aggressive price (zero-overfill)
        lot = po.lot_size()
        gap = remaining - pending_vol
        vol = self._round_volume(gap, lot)
        if vol < lot:
            return cancels, None
        vol = min(vol, self._max_child)

        # v1.2: clip by ledger available_to_send_qty (hard cap)
        ledger = self._ledgers.get(oid)
        if ledger is not None and _SafetyChecks is not None:
            vol = _SafetyChecks.clip_order_qty(vol, ledger, lot)
            if vol < lot:
                return cancels, None

        price = self._get_aggressive_price(po.symbol, po.side)
        if price is None:
            # Fallback to mid if no aggressive price available
            price = self._get_mid(po.symbol, po)
        if price is None:
            return cancels, None

        order = self._prepare_child_order(oid, po, vol, price, now)
        return cancels, order

    # =========================================================================
    # Cancel helpers
    # =========================================================================

    def _collect_stale_cancels(self, oid: str, po: ParentOrder,
                               now: datetime, timeout_sec: float,
                               extend: float, force: bool) -> List[str]:
        """
        Cancel orders older than timeout_sec.
        If force=False and order is still at best price, extend timeout up to
        extend × timeout_sec to preserve queue priority (price-aware 追单).
        Returns list of engine order_ids to cancel.
        """
        to_cancel = []
        active_set = self.active_pending_by_parent.get(oid)
        if not active_set:
            return to_cancel

        max_age = timeout_sec * extend

        for cl_id in list(active_set):
            info = self.pending_orders.get(cl_id)
            if info is None or not info.get('active', True):
                active_set.discard(cl_id)
                continue
            order_id = self.cl_to_order_id.get(cl_id)
            if order_id is None:
                continue  # haven't received rsp yet

            age = (now - info['submit_time']).total_seconds()
            if age <= timeout_sec:
                continue  # base timeout not reached

            # Base timeout exceeded — check best price before cancelling
            if not force and age < max_age:
                tick = self.latest_tick.get(info.get('symbol', ''))
                if tick is not None:
                    price = info.get('price_int', 0)
                    side  = info.get('side', 0)
                    best  = (tick['bid_price'][0] if side == 1
                             else tick['ask_price'][0])
                    if best > 0 and price == best:
                        continue  # still at best price — preserve queue

            # Cancel — update ledger and state machine before appending
            info['active'] = False
            active_set.discard(cl_id)
            parent_oid = info.get('parent_order_id', oid)
            ledger = self._ledgers.get(parent_oid)
            if ledger is not None:
                try:
                    ledger.on_cancel_requested(cl_id)
                except Exception:
                    pass
            if self._state_machine is not None:
                try:
                    self._state_machine.request_cancel(cl_id, now)
                except Exception:
                    pass
            to_cancel.append(order_id)

        return to_cancel

    # =========================================================================
    # Order creation helper
    # =========================================================================

    def _prepare_child_order(self, oid: str, po: ParentOrder,
                              volume: int, price_int: int,
                              now: datetime) -> dict:
        """Register a child order in pending_orders and return the order dict."""
        cl_id = str(self._cl_order_id)
        self._cl_order_id += 1

        side_enum = (OrderSidePy.OrderSide_Bid if po.side == 1
                     else OrderSidePy.OrderSide_Ask)

        order = {
            'symbol':      po.symbol,
            'volume':      volume,
            'price':       price_int,
            'side':        side_enum,
            'order_type':  OrderTypePy.OrderType_LMT,
            'hedge_flag':  HedgeFlagPy.HedgeFlag_Placeholder,
            'cl_order_id': cl_id,
            'ext_info':    '',
        }

        self.pending_orders[cl_id] = {
            'parent_order_id': oid,
            'symbol':          po.symbol,
            'side':            po.side,
            'volume':          volume,
            'price_int':       price_int,
            'submit_time':     now,
            'active':          True,
        }
        self.pending_filled[cl_id] = 0
        self.active_pending_by_parent[oid].add(cl_id)

        # v1.2: ledger and state machine registration
        ledger = self._ledgers.get(oid)
        if ledger is not None:
            try:
                ledger.on_order_sent(cl_id, volume)
            except ValueError as _ve:
                # Available quantity exhausted — revert registration and skip
                print(f"[Ledger] BLOCKED order cl={cl_id} oid={oid}: {_ve}")
                self.pending_orders.pop(cl_id, None)
                self.pending_filled.pop(cl_id, None)
                self.active_pending_by_parent[oid].discard(cl_id)
                self._cl_order_id -= 1
                return None  # caller must handle None
        if self._state_machine is not None:
            price_yuan = price_int / self.aug_cons
            try:
                self._state_machine.register(cl_id, oid, volume, now, price_yuan)
            except Exception as _se:
                pass  # non-fatal

        return order

    # =========================================================================
    # Order / trade callbacks
    # =========================================================================

    def on_order_rsp(self, order_rsp_list, user_data):
        try:
            for rsp in order_rsp_list:
                rsp = _AttrDict(rsp)
                cl_id = rsp.cl_order_id
                if isinstance(cl_id, bytes):
                    cl_id = cl_id.decode('utf-8')
                cl_id = str(cl_id)
                if cl_id not in self.pending_orders:
                    continue

                order_id = rsp.order_id
                if isinstance(order_id, bytes):
                    order_id = order_id.decode('utf-8')
                self.cl_to_order_id[cl_id] = str(order_id)
                self.order_id_to_cl[str(order_id)] = cl_id
                if rsp.err_code != 0:
                    print(f"[OrderRsp] ERROR cl={cl_id} err={rsp.err_code} msg={rsp.err_msg}")
                    info = self.pending_orders[cl_id]
                    info['active'] = False
                    parent_oid = info.get('parent_order_id', '')
                    self.active_pending_by_parent[parent_oid].discard(cl_id)
                    # v1.2: ledger + state machine rejection
                    ledger = self._ledgers.get(parent_oid)
                    if ledger is not None:
                        try:
                            ledger.on_order_rejected(cl_id, info.get('volume', 0))
                        except Exception:
                            pass
                    if self._state_machine is not None:
                        try:
                            self._state_machine.confirm_reject(cl_id, self.now)
                        except Exception:
                            pass
                else:
                    # v1.2: order acknowledged working
                    info = self.pending_orders.get(cl_id, {})
                    parent_oid = info.get('parent_order_id', '')
                    ledger = self._ledgers.get(parent_oid)
                    if ledger is not None:
                        try:
                            ledger.on_order_working(cl_id, info.get('volume', 0))
                        except Exception:
                            pass
                    if self._state_machine is not None:
                        try:
                            self._state_machine.transition_to_working(cl_id, self.now)
                        except Exception:
                            pass
        except Exception as e:
            print(f"[ERROR on_order_rsp] {e}")
            import traceback; traceback.print_exc()

    def on_order(self, order, user_data):
        try:
            order = _AttrDict(order)
            cl_id = order.cl_order_id
            if isinstance(cl_id, bytes):
                cl_id = cl_id.decode('utf-8')
            cl_id = str(cl_id)
            if cl_id not in self.pending_orders:
                return

            info = self.pending_orders[cl_id]
            parent_oid = info['parent_order_id']
            po = self.parent_orders.get(parent_oid)
            if po is None:
                return

            status = order.order_status
            ledger = self._ledgers.get(parent_oid)

            if status in (3, 4):
                # Partial (3) or full fill (4)
                prev_filled    = self.pending_filled.get(cl_id, 0)
                current_filled = int(order.filled_volume)
                diff = current_filled - prev_filled
                self.pending_filled[cl_id] = current_filled

                if diff > 0:
                    po.filled_volume  += diff
                    po.filled_turnover += order.filled_price * diff
                    self._record_fill(parent_oid, self.now.timestamp(), diff)
                    # v1.2: ledger + state machine fill
                    if ledger is not None:
                        try:
                            ledger.on_fill(cl_id, diff)
                        except Exception:
                            pass
                    if self._state_machine is not None:
                        try:
                            self._state_machine.record_fill(cl_id, diff, self.now)
                        except Exception:
                            pass

                if status == 4:
                    info['active'] = False
                    self.active_pending_by_parent[parent_oid].discard(cl_id)
                    self.child_order_final_status[cl_id] = 'filled'
                    if po.filled_volume >= po.total_volume:
                        po.is_complete = True

            elif status == 2:
                # Working/acknowledged (may not always be sent)
                if ledger is not None:
                    try:
                        ledger.on_order_working(cl_id, info.get('volume', 0))
                    except Exception:
                        pass
                if self._state_machine is not None:
                    try:
                        self._state_machine.transition_to_working(cl_id, self.now)
                    except Exception:
                        pass

            elif status in (6, 7):
                # Cancelled (6) or rejected (7)
                info['active'] = False
                self.active_pending_by_parent[parent_oid].discard(cl_id)
                filled_so_far = self.pending_filled.get(cl_id, 0)
                self.child_order_final_status[cl_id] = (
                    'cancelled' if status == 6 else 'rejected'
                ) if filled_so_far == 0 else 'partial_cancel'

                # v1.2: ledger + state machine terminal
                if status == 6:
                    remaining = max(0, info.get('volume', 0) - filled_so_far)
                    if ledger is not None:
                        try:
                            ledger.on_cancel_confirmed(cl_id, remaining)
                        except Exception:
                            pass
                    if self._state_machine is not None:
                        try:
                            self._state_machine.confirm_cancel(cl_id, remaining, self.now)
                        except Exception:
                            pass
                else:  # rejected
                    if ledger is not None:
                        try:
                            ledger.on_order_rejected(cl_id, info.get('volume', 0))
                        except Exception:
                            pass
                    if self._state_machine is not None:
                        try:
                            self._state_machine.confirm_reject(cl_id, self.now)
                        except Exception:
                            pass

        except Exception as e:
            print(f"[ERROR on_order] {e}")
            import traceback; traceback.print_exc()

    def on_trade(self, trade, user_data):
        try:
            trade = _AttrDict(trade)
            if trade.exec_type == 1:
                order_id_raw = trade.order_id
                oid_str = (order_id_raw.decode('utf-8') if isinstance(order_id_raw, bytes)
                           else str(order_id_raw))
                cl_id  = self.order_id_to_cl.get(oid_str, '')
                p_oid  = (self.pending_orders[cl_id]['parent_order_id']
                          if cl_id in self.pending_orders else '')
                sym = trade.symbol
                if isinstance(sym, bytes):
                    sym = sym.decode('utf-8')
                self.trade_log.append({
                    'time':            str(self.now),
                    'symbol':          sym,
                    'parent_order_id': p_oid,
                    'order_id':        oid_str,
                    'side':            int(trade.side) if hasattr(trade, 'side') else 0,
                    'volume':          int(trade.volume),
                    'price':           int(trade.price),
                })
        except Exception as e:
            print(f"[ERROR on_trade] {e}")

    # =========================================================================
    # Exit: print results and save YAML
    # =========================================================================

    def _write_child_orders_parquet(self) -> None:
        """Write child order records to parquet for post-hoc analysis."""
        try:
            import pandas as pd
            rows = []
            for cl_id, info in self.pending_orders.items():
                filled_vol = self.pending_filled.get(cl_id, 0)
                price_real = info['price_int'] / self.aug_cons
                filled_turnover = price_real * filled_vol
                final_status = self.child_order_final_status.get(cl_id)
                if final_status is None:
                    final_status = 'filled' if filled_vol >= info['volume'] else 'active'
                rows.append({
                    'cl_id':           cl_id,
                    'parent_order_id': info['parent_order_id'],
                    'symbol':          info['symbol'],
                    'side':            int(info['side']),
                    'volume':          int(info['volume']),
                    'price':           price_real,
                    'submit_time':     pd.Timestamp(info['submit_time']),
                    'fill_status':     final_status,
                    'filled_volume':   int(filled_vol),
                    'filled_turnover': float(filled_turnover),
                })
            if not rows:
                return
            df = pd.DataFrame(rows)
            out_path = os.path.join(self._results_dir,
                                    f'child_orders{self._tag_suffix}_{self.date_str}.parquet')
            df.to_parquet(out_path, index=False)
            print(f"Child orders saved to {out_path} ({len(rows)} records)")
        except Exception as exc:
            print(f"[WARN] Failed to write child orders parquet: {exc}")

    def on_exit(self, reason, user_data):
        try:
            for oid in list(self._pending_reprice.keys()):
                self._drop_pending_reprice(oid, self.now, 'available_qty_exhausted')

            print("\n" + "=" * 70)
            print("TWAP EXECUTION RESULTS")
            print("=" * 70)

            results = []
            for oid, po in self.parent_orders.items():
                completion = po.completion_rate()
                exec_vwap  = po.execution_vwap()   # raw ×10000
                bm = self.benchmarks[oid]
                twap = bm.get_twap()  # raw ×10000
                vwap = bm.get_vwap()  # raw ×10000

                # Saving in BP: positive = beat benchmark
                twap_saving = vwap_saving = 0.0
                if twap > 0 and exec_vwap > 0:
                    if po.side == 1:  # BUY: bought cheaper = positive
                        twap_saving = (1.0 - exec_vwap / twap) * 10000
                        vwap_saving = (1.0 - exec_vwap / vwap) * 10000 if vwap > 0 else 0.0
                    else:             # SELL: sold higher = positive
                        twap_saving = (exec_vwap / twap - 1.0) * 10000
                        vwap_saving = (exec_vwap / vwap - 1.0) * 10000 if vwap > 0 else 0.0

                results.append({
                    'order_id':      oid,
                    'symbol':        po.symbol,
                    'side':          'BUY' if po.side == 1 else 'SELL',
                    'total_vol':     po.total_volume,
                    'filled_vol':    po.filled_volume,
                    'completion':    round(completion, 4),
                    'exec_vwap':     round(exec_vwap / self.aug_cons, 4) if exec_vwap else 0,
                    'twap':          round(twap / self.aug_cons, 4) if twap > 0 else 0,
                    'vwap':          round(vwap / self.aug_cons, 4) if vwap > 0 else 0,
                    'twap_saving_bp': round(twap_saving, 4),
                    'vwap_saving_bp': round(vwap_saving, 4),
                })
                status = 'DONE' if completion >= 1.0 else f'{completion:.1%}'
                print(f"  {po.symbol} {results[-1]['side']:4s} "
                      f"{po.filled_volume:>8}/{po.total_volume:<8} "
                      f"[{status}]  vwap={results[-1]['exec_vwap']:.4f}  "
                      f"twap_saving={twap_saving:+.2f}bp")

            total_orders   = len(results)
            completed      = [r for r in results if r['completion'] >= 1.0]
            avg_completion = sum(r['completion'] for r in results) / max(total_orders, 1)
            if completed:
                import numpy as np
                mean_twap = np.mean([r['twap_saving_bp'] for r in completed])
                mean_vwap = np.mean([r['vwap_saving_bp'] for r in completed])
                print(f"\nTotal: {total_orders}  100%-filled: {len(completed)}  "
                      f"avg completion: {avg_completion:.1%}  trades: {len(self.trade_log)}")
                print(f"TWAP saving: {mean_twap:+.2f} BP   VWAP saving: {mean_vwap:+.2f} BP")
            else:
                print(f"\nTotal: {total_orders}  avg completion: {avg_completion:.1%}  "
                      f"trades: {len(self.trade_log)}")

            # Save results to results/{version}/ — use orders_tag suffix if set
            os.makedirs(self._results_dir, exist_ok=True)
            out_path = os.path.join(self._results_dir,
                                    f'results{self._tag_suffix}_{self.date_str}.yaml')
            with open(out_path, 'w', encoding='utf-8') as f:
                yaml.dump({'date': self.date_str, 'results': results,
                           'trade_count': len(self.trade_log)},
                          f, default_flow_style=False, allow_unicode=True)
            print(f"Results saved to {out_path}")

            # Save child orders for analysis feature
            self._write_child_orders_parquet()

            # Flush adaptive decision log
            if self._adaptive and hasattr(self, '_scorer'):
                try:
                    self._scorer.close()
                    print("[Adaptive] Decision log flushed.")
                except Exception as _ae:
                    print(f"[Adaptive] Decision log flush error: {_ae}")

            # Notify monitor of completion
            try:
                if getattr(self, '_monitor', None) is not None:
                    self._monitor.task_completed(
                        completed_orders=len(completed),
                        total_orders=total_orders,
                        final_stats={
                            'avg_completion': round(avg_completion, 4),
                            'trade_count': len(self.trade_log),
                        },
                    )
            except Exception:
                pass

        except Exception as e:
            print(f"[ERROR on_exit] {e}")
            import traceback; traceback.print_exc()
            try:
                if getattr(self, '_monitor', None) is not None:
                    self._monitor.task_failed(error=str(e))
            except Exception:
                pass

    def run(self):
        strategy_run()


# =============================================================================
# Entry point
# =============================================================================

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Minimal TWAP Execution Strategy')
    parser.add_argument('--date', type=str, default='20251219',
                        help='Trading date YYYYMMDD')
    parser.add_argument('--orders-tag', type=str, default='',
                        help='Load parent_orders_{tag}_{date}.yaml instead of default')
    args = parser.parse_args()

    base = os.path.dirname(os.path.realpath(sys.argv[0]))
    overrides = {'orders_tag': args.orders_tag} if args.orders_tag else None
    strategy = TwapStrategy(config_dir=base, log_dir=base, date_str=args.date,
                            config_overrides=overrides)
    strategy.run()

    # Cleanup temp DB and SQLite WAL side-files after engine releases it
    try:
        temp_db = getattr(strategy, '_temp_db_path', None)
        if temp_db:
            for suffix in ('', '-shm', '-wal'):
                p = temp_db + suffix
                if os.path.exists(p):
                    os.remove(p)
                    print(f"[Cleanup] Deleted: {p}")
    except Exception as e:
        print(f"[WARN] Failed to delete temp DB: {e}")
