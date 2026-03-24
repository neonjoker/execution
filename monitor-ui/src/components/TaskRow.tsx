import type { Task } from '../types';
import { HeartbeatBadge } from './HeartbeatBadge';
import { Link } from 'react-router-dom';

interface Props {
  task: Task;
}

export function TaskRow({ task }: Props) {
  const pct = Math.round(task.progress_pct);
  const orderStr = task.total_orders != null
    ? `${task.completed_orders} / ${task.total_orders}`
    : `${task.completed_orders} / ?`;

  return (
    <tr>
      <td />
      <td style={{ paddingLeft: 32 }}>
        <Link to={`/tasks/${task.task_id}`} style={{ fontFamily: 'monospace', fontSize: 12 }}>
          {task.trade_date}
        </Link>
      </td>
      <td>{task.worker_index ?? '-'}</td>
      <td style={{ fontFamily: 'monospace', fontSize: 12 }}>{task.pid}</td>
      <td>
        <HeartbeatBadge status={task.status} lastHeartbeatAt={task.last_heartbeat_at} />
      </td>
      <td>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <div style={{
            flex: 1, height: 8, background: '#e5e7eb', borderRadius: 4, overflow: 'hidden',
            minWidth: 80,
          }}>
            <div style={{
              height: '100%', width: `${pct}%`,
              background: task.status === 'error' ? '#ef4444' : '#3b82f6',
              transition: 'width 0.3s',
            }} />
          </div>
          <span style={{ fontSize: 12, minWidth: 36 }}>{pct}%</span>
        </div>
      </td>
      <td style={{ fontFamily: 'monospace', fontSize: 12 }}>{orderStr}</td>
      <td style={{ fontFamily: 'monospace', fontSize: 11, color: '#6b7280' }}>
        {task.last_heartbeat_at
          ? new Date(task.last_heartbeat_at).toLocaleTimeString()
          : '-'}
      </td>
      <td />
    </tr>
  );
}
