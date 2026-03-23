import { useEffect, useRef, useState } from 'react';
import type { Run, Task } from '../types';
import { RunTable } from '../components/RunTable';
import { createWsConnection } from '../services/ws';
import { fetchRuns, fetchTasks } from '../services/api';

const WS_URL = `ws://${window.location.host}/ws`;
const POLL_INTERVAL_MS = 5000;

export function Dashboard() {
  const [runs,  setRuns]  = useState<Run[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [wsOk,  setWsOk]  = useState(false);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    // Try WebSocket first
    let wsActive = false;

    const destroy = createWsConnection(
      WS_URL,
      (snapshot) => {
        wsActive = true;
        setWsOk(true);
        setRuns(snapshot.runs);
        setTasks(snapshot.tasks);
        // Stop polling if WS is up
        if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
      },
      (msg) => {
        if (!wsActive) return;
        const { type, data } = msg;
        if (type === 'task_update' || type === 'task_added') {
          const t = data as Task;
          setTasks(prev => {
            const idx = prev.findIndex(x => x.task_id === t.task_id);
            return idx >= 0 ? prev.map((x, i) => i === idx ? t : x) : [...prev, t];
          });
        } else if (type === 'run_update' || type === 'run_added') {
          const r = data as Run;
          setRuns(prev => {
            const idx = prev.findIndex(x => x.run_id === r.run_id);
            return idx >= 0 ? prev.map((x, i) => i === idx ? r : x) : [...prev, r];
          });
        }
      },
    );

    // Start HTTP polling as fallback (will be cleared if WS connects)
    const poll = async () => {
      if (wsActive) return;
      try {
        const [r, t] = await Promise.all([fetchRuns(), fetchTasks()]);
        setRuns(r);
        setTasks(t);
      } catch { /* ignore */ }
    };
    poll();
    pollRef.current = setInterval(poll, POLL_INTERVAL_MS);

    return () => {
      destroy();
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, []);

  const activeRuns   = runs.filter(r => r.status === 'active' || r.status === 'stale');
  const historicRuns = runs.filter(r => r.status === 'complete' || r.status === 'error');

  return (
    <div style={{ padding: 24, maxWidth: 1200, margin: '0 auto', fontFamily: 'system-ui, sans-serif' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 24 }}>
        <h1 style={{ margin: 0, fontSize: 22 }}>Execution Monitor</h1>
        <span style={{
          fontSize: 11, padding: '2px 8px', borderRadius: 4,
          background: wsOk ? '#dcfce7' : '#fef3c7',
          color: wsOk ? '#166534' : '#92400e',
        }}>
          {wsOk ? 'Live (WebSocket)' : 'Polling'}
        </span>
      </div>

      <section style={{ marginBottom: 32 }}>
        <h2 style={{ fontSize: 16, marginBottom: 8, color: '#111827' }}>Active Runs</h2>
        <RunTable
          runs={activeRuns}
          tasks={tasks}
          emptyMessage="No active runs"
        />
      </section>

      {historicRuns.length > 0 && (
        <section>
          <h2 style={{ fontSize: 16, marginBottom: 8, color: '#6b7280' }}>Completed Runs</h2>
          <RunTable
            runs={historicRuns}
            tasks={tasks}
            emptyMessage="No completed runs"
          />
        </section>
      )}
    </div>
  );
}
