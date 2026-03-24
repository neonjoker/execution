export interface Task {
  task_id: string;
  run_id: string;
  pid: number;
  trade_date: string;
  worker_index: number | null;
  status: 'active' | 'complete' | 'stale' | 'error';
  last_heartbeat_at: string | null;
  progress_pct: number;
  completed_orders: number;
  total_orders: number | null;
  stats_snapshot: Record<string, unknown> | null;
  started_at: string;
  completed_at: string | null;
  error_message: string | null;
}

export interface Run {
  run_id: string;
  template_name: string;
  version: string;
  codename: string | null;
  orders_tag: string | null;
  status: 'active' | 'complete' | 'stale' | 'error';
  created_at: string;
  updated_at: string;
  task_count: number;
  active_task_count: number;
  complete_task_count: number;
  tasks?: Task[];
}

export interface EventRecord {
  id: number;
  event_type: string;
  received_at: string;
  strategy_time: string | null;
  payload: Record<string, unknown>;
}

// Child-order analysis types (feature 002)

export interface ParentOrderSummary {
  parent_order_id: string;
  symbol: string;
  side: number;
  total_qty: number;
  start_time: string;
  end_time: string;
  run_id: string;
  trade_date: string;
  task_id: string;
}

export interface ChildOrderRecord {
  cl_id: string;
  parent_order_id: string;
  symbol: string;
  side: number;
  volume: number;
  price: number;
  submit_time: string;
  fill_status: string;
  filled_volume: number;
  filled_turnover: number;
  is_ours: boolean;
}

export interface PriceTick {
  timestamp: string;
  price: number;
  bid_price: number;
  ask_price: number;
  volume: number;
}

export interface ExecutionProgressPoint {
  timestamp: string;
  cumulative_qty: number;
  cumulative_pct: number;
  is_ours: boolean;
}

export interface AnalysisResponse {
  parent_order: ParentOrderSummary;
  price_series: PriceTick[];
  our_orders: ChildOrderRecord[];
  tca_orders: ChildOrderRecord[] | null;
  our_progress: ExecutionProgressPoint[];
  tca_progress: ExecutionProgressPoint[] | null;
  has_tca_data: boolean;
  tca_unavailable_reason: string | null;
  fuzzy_match_tolerance_sec: number;
}

export interface ParentOrderListResponse {
  parent_orders: ParentOrderSummary[];
  run_id: string;
  run_status: string;
  total_count: number;
}
