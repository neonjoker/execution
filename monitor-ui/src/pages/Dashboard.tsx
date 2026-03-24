import { useEffect, useRef, useState, useCallback } from 'react';
import type { Run, Task } from '../types';
import { RunTable } from '../components/RunTable';
import { createWsConnection } from '../services/ws';
import { fetchRuns, fetchTasks, deleteRuns as apiDeleteRuns } from '../services/api';

const WS_URL = `ws://${window.location.host}/ws`;
const POLL_INTERVAL_MS = 5000;

export function Dashboard() {
  const [runs,  setRuns]  = useState<Run[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [wsOk,  setWsOk]  = useState(false);
  const [selectedRunIds, setSelectedRunIds] = useState<Set<string>>(new Set());
  const [isDeleting, setIsDeleting] = useState(false);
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
        } else if (type === 'run_deleted' || type === 'task_deleted') {
          // Handle deletion broadcasts - refresh from server
          refreshData();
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

  const refreshData = useCallback(async () => {
    try {
      const [r, t] = await Promise.all([fetchRuns(), fetchTasks()]);
      setRuns(r);
      setTasks(t);
    } catch { /* ignore */ }
  }, []);

  const handleToggleSelect = useCallback((runId: string) => {
    setSelectedRunIds(prev => {
      const next = new Set(prev);
      if (next.has(runId)) {
        next.delete(runId);
      } else {
        next.add(runId);
      }
      return next;
    });
  }, []);

  const handleSelectAll = useCallback((runIds: string[]) => {
    setSelectedRunIds(new Set(runIds));
  }, []);

  const handleDeleteSelected = useCallback(async () => {
    if (selectedRunIds.size === 0) return;
    const ids = Array.from(selectedRunIds);
    if (!confirm(`Delete ${ids.length} selected run(s)? This will permanently remove them from the database.`)) {
      return;
    }
    setIsDeleting(true);
    try {
      await apiDeleteRuns(ids);
      setSelectedRunIds(new Set());
      await refreshData();
    } catch (err) {
      alert(`Delete failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setIsDeleting(false);
    }
  }, [selectedRunIds, refreshData]);

  const activeRuns   = runs.filter(r => r.status === 'active' || r.status === 'stale');
  const historicRuns = runs.filter(r => r.status === 'complete' || r.status === 'error');
  const hasSelection = selectedRunIds.size > 0;

  return (
    <div style={{ padding: 24, maxWidth: 1200, margin: '0 auto', fontFamily: 'system-ui, sans-serif' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 24, flexWrap: 'wrap' }}>
        <h1 style={{ margin: 0, fontSize: 22 }}>Execution Monitor</h1>
        <span style={{
          fontSize: 11, padding: '2px 8px', borderRadius: 4,
          background: wsOk ? '#dcfce7' : '#fef3c7',
          color: wsOk ? '#166534' : '#92400e',
        }}>
          {wsOk ? 'Live (WebSocket)' : 'Polling'}
        </span>
        {hasSelection && (
          <>
            <span style={{ fontSize: 13, color: '#6b7280' }}>
              {selectedRunIds.size} run(s) selected
            </span>
            <button
              onClick={handleDeleteSelected}
              disabled={isDeleting}
              style={{
                padding: '4px 12px', borderRadius: 4, border: 'none',
                background: isDeleting ? '#9ca3af' : '#ef4444',
                color: 'white', fontWeight: 600, cursor: isDeleting ? 'not-allowed' : 'pointer',
              }}
            >
              {isDeleting ? 'Deleting...' : `Delete ${selectedRunIds.size}`}
            </button>
          </>
        )}
      </div>

      <section style={{ marginBottom: 32 }}>
        <h2 style={{ fontSize: 16, marginBottom: 8, color: '#111827' }}>Active Runs</h2>
        <RunTable
          runs={activeRuns}
          tasks={tasks}
          emptyMessage="No active runs"
          selectedRunIds={selectedRunIds}
          onToggleSelect={handleToggleSelect}
          onSelectAll={handleSelectAll}
          disabled={isDeleting}
        />
      </section>

      {historicRuns.length > 0 && (
        <section>
          <h2 style={{ fontSize: 16, marginBottom: 8, color: '#6b7280' }}>Completed Runs</h2>
          <RunTable
            runs={historicRuns}
            tasks={tasks}
            emptyMessage="No completed runs"
            selectedRunIds={selectedRunIds}
            onToggleSelect={handleToggleSelect}
            onSelectAll={handleSelectAll}
            disabled={isDeleting}
          />
        </section>
      )}
    </div>
  );
}
