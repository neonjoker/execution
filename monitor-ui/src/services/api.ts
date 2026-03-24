import type { Run, Task, EventRecord } from '../types';

export async function fetchRuns(): Promise<Run[]> {
  const res = await fetch('/api/runs');
  if (!res.ok) throw new Error(`GET /api/runs: ${res.status}`);
  const data = await res.json();
  return data.runs as Run[];
}

export async function fetchTasks(runId?: string): Promise<Task[]> {
  const url = runId ? `/api/tasks?run_id=${encodeURIComponent(runId)}` : '/api/tasks';
  const res = await fetch(url);
  if (!res.ok) throw new Error(`GET ${url}: ${res.status}`);
  const data = await res.json();
  return data.tasks as Task[];
}

export async function fetchTask(taskId: string): Promise<Task> {
  const res = await fetch(`/api/tasks/${encodeURIComponent(taskId)}`);
  if (!res.ok) throw new Error(`GET /api/tasks/${taskId}: ${res.status}`);
  return res.json() as Promise<Task>;
}

export async function fetchTaskEvents(
  taskId: string,
  limit = 100,
  offset = 0,
  eventType?: string,
): Promise<{ total: number; events: EventRecord[] }> {
  let url = `/api/tasks/${encodeURIComponent(taskId)}/events?limit=${limit}&offset=${offset}`;
  if (eventType) url += `&event_type=${encodeURIComponent(eventType)}`;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`GET events: ${res.status}`);
  return res.json();
}

export async function deleteRuns(runIds: string[]): Promise<{ deleted: number; tasks_deleted: number }> {
  const url = `/api/runs?run_ids=${encodeURIComponent(runIds.join(','))}`;
  const res = await fetch(url, { method: 'DELETE' });
  if (!res.ok) throw new Error(`DELETE /api/runs: ${res.status}`);
  return res.json();
}

export async function fetchParentOrders(runId: string) {
  const res = await fetch(`/api/analysis/${encodeURIComponent(runId)}/parent-orders`);
  if (!res.ok) throw new Error(`GET /api/analysis/${runId}/parent-orders: ${res.status}`);
  return res.json();
}

export async function fetchAnalysis(
  parentOrderId: string,
  runId: string,
  includeTca = true,
  tcaToleranceSec = 5,
  timeoutMs = 30000,
) {
  const params = new URLSearchParams({
    run_id: runId,
    include_tca: String(includeTca),
    tca_tolerance_sec: String(tcaToleranceSec),
  });
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(
      `/api/analysis/${encodeURIComponent(parentOrderId)}?${params}`,
      { signal: controller.signal },
    );
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new Error(`请求超时（>${timeoutMs / 1000}s），后端未响应`);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}
