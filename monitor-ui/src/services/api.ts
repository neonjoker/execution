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
