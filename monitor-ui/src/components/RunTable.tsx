import type { Run, Task } from '../types';
import { TaskRow } from './TaskRow';
import { HeartbeatBadge } from './HeartbeatBadge';
import { EmptyState } from './EmptyState';

const TH: React.CSSProperties = {
  textAlign: 'left', padding: '6px 8px', background: '#f3f4f6',
  fontWeight: 600, fontSize: 12, borderBottom: '1px solid #e5e7eb',
};
const TD: React.CSSProperties = { padding: '6px 8px', borderBottom: '1px solid #f3f4f6', fontSize: 13 };

interface Props {
  runs: Run[];
  tasks: Task[];
  emptyMessage?: string;
}

export function RunTable({ runs, tasks, emptyMessage }: Props) {
  return (
    <table style={{ width: '100%', borderCollapse: 'collapse' }}>
      <thead>
        <tr>
          <th style={TH}>Run / Date</th>
          <th style={TH}>Worker</th>
          <th style={TH}>PID</th>
          <th style={TH}>Status</th>
          <th style={TH}>Progress</th>
          <th style={TH}>Orders</th>
          <th style={TH}>Last Heartbeat</th>
        </tr>
      </thead>
      <tbody>
        {runs.length === 0 ? (
          <EmptyState message={emptyMessage} />
        ) : (
          runs.map(run => {
            const runTasks = tasks.filter(t => t.run_id === run.run_id);
            return (
              <>
                <tr key={run.run_id} style={{ background: '#fafafa' }}>
                  <td style={{ ...TD, fontWeight: 600 }}>
                    <span style={{ fontFamily: 'monospace', fontSize: 12 }}>
                      {run.run_id}
                    </span>
                    {' '}
                    <span style={{ color: '#6b7280', fontSize: 11 }}>
                      {run.template_name} {run.version}
                      {run.orders_tag ? ` [${run.orders_tag}]` : ''}
                    </span>
                  </td>
                  <td style={TD} />
                  <td style={TD} />
                  <td style={TD}>
                    <HeartbeatBadge status={run.status} lastHeartbeatAt={null} />
                    <span style={{ marginLeft: 6, fontSize: 11, color: '#6b7280' }}>
                      {run.active_task_count}↑ {run.complete_task_count}✓ / {run.task_count}
                    </span>
                  </td>
                  <td style={TD} />
                  <td style={TD} />
                  <td style={{ ...TD, fontSize: 11, color: '#6b7280' }}>
                    {new Date(run.created_at).toLocaleString()}
                  </td>
                </tr>
                {runTasks.map(task => (
                  <TaskRow key={task.task_id} task={task} />
                ))}
              </>
            );
          })
        )}
      </tbody>
    </table>
  );
}
