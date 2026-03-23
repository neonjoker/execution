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
