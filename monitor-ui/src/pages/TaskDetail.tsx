import { useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import type { Task, EventRecord } from '../types';
import { fetchTask, fetchTaskEvents } from '../services/api';
import { HeartbeatBadge } from '../components/HeartbeatBadge';

const PAGE_SIZE = 50;

export function TaskDetail() {
  const { taskId } = useParams<{ taskId: string }>();
  const [task, setTask]   = useState<Task | null>(null);
  const [events, setEvents] = useState<EventRecord[]>([]);
  const [total, setTotal]   = useState(0);
  const [offset, setOffset] = useState(0);
  const [error, setError]   = useState<string | null>(null);

  useEffect(() => {
    if (!taskId) return;
    fetchTask(taskId)
      .then(setTask)
      .catch(e => setError(String(e)));
  }, [taskId]);

  useEffect(() => {
    if (!taskId) return;
    fetchTaskEvents(taskId, PAGE_SIZE, offset)
      .then(({ total, events }) => { setTotal(total); setEvents(events); })
      .catch(e => setError(String(e)));
  }, [taskId, offset]);

  if (error) return <div style={{ padding: 24, color: '#ef4444' }}>{error}</div>;
  if (!task) return <div style={{ padding: 24 }}>Loading…</div>;

  const pct = Math.round(task.progress_pct);

  return (
    <div style={{ padding: 24, maxWidth: 1000, margin: '0 auto' }}>
      <div style={{ marginBottom: 16 }}>
        <Link to="/">← Dashboard</Link>
      </div>
      <h2 style={{ marginBottom: 8 }}>Task Detail</h2>

      <table style={{ borderCollapse: 'collapse', marginBottom: 24 }}>
        <tbody>
          {[
            ['Task ID',      task.task_id],
            ['Run ID',       task.run_id],
            ['Trade Date',   task.trade_date],
            ['PID',          task.pid],
            ['Worker Index', task.worker_index ?? '-'],
            ['Status',       <HeartbeatBadge status={task.status} lastHeartbeatAt={task.last_heartbeat_at} />],
            ['Started At',   task.started_at],
            ['Completed At', task.completed_at ?? '-'],
            ['Error',        task.error_message ?? '-'],
          ].map(([label, value]) => (
            <tr key={String(label)}>
              <td style={{ padding: '4px 16px 4px 0', fontWeight: 600, fontSize: 13, color: '#374151' }}>{label}</td>
              <td style={{ padding: '4px 0', fontSize: 13 }}>{value}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <div style={{ marginBottom: 24 }}>
        <div style={{ fontWeight: 600, marginBottom: 4 }}>Progress: {pct}%</div>
        <div style={{ background: '#e5e7eb', borderRadius: 6, height: 12, overflow: 'hidden', maxWidth: 400 }}>
          <div style={{ height: '100%', width: `${pct}%`, background: '#3b82f6', transition: 'width 0.3s' }} />
        </div>
        <div style={{ marginTop: 4, fontSize: 13, color: '#6b7280' }}>
          {task.completed_orders} / {task.total_orders ?? '?'} orders completed
        </div>
      </div>

      <h3 style={{ marginBottom: 8 }}>Event Log ({total} total)</h3>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
        <thead>
          <tr>
            {['#', 'Type', 'Received At', 'Strategy Time', 'Payload Preview'].map(h => (
              <th key={h} style={{ textAlign: 'left', padding: '6px 8px', background: '#f3f4f6', borderBottom: '1px solid #e5e7eb' }}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {events.map(ev => (
            <tr key={ev.id}>
              <td style={{ padding: '4px 8px', borderBottom: '1px solid #f3f4f6', fontFamily: 'monospace' }}>{ev.id}</td>
              <td style={{ padding: '4px 8px', borderBottom: '1px solid #f3f4f6' }}>{ev.event_type}</td>
              <td style={{ padding: '4px 8px', borderBottom: '1px solid #f3f4f6', fontFamily: 'monospace' }}>{ev.received_at}</td>
              <td style={{ padding: '4px 8px', borderBottom: '1px solid #f3f4f6', fontFamily: 'monospace' }}>{ev.strategy_time ?? '-'}</td>
              <td style={{ padding: '4px 8px', borderBottom: '1px solid #f3f4f6', fontFamily: 'monospace', maxWidth: 300, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {JSON.stringify(ev.payload).slice(0, 120)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div style={{ marginTop: 12, display: 'flex', gap: 8 }}>
        <button disabled={offset === 0} onClick={() => setOffset(o => Math.max(0, o - PAGE_SIZE))}>← Prev</button>
        <span style={{ fontSize: 13, alignSelf: 'center' }}>
          {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
        </span>
        <button disabled={offset + PAGE_SIZE >= total} onClick={() => setOffset(o => o + PAGE_SIZE)}>Next →</button>
      </div>
    </div>
  );
}
