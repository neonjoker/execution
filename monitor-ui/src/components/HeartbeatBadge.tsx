interface Props {
  status: string;
  lastHeartbeatAt: string | null;
}

const STATUS_STYLE: Record<string, string> = {
  active:   'background:#22c55e;color:#fff',
  stale:    'background:#f59e0b;color:#fff',
  complete: 'background:#6b7280;color:#fff',
  error:    'background:#ef4444;color:#fff',
};

export function HeartbeatBadge({ status, lastHeartbeatAt }: Props) {
  const style = STATUS_STYLE[status] ?? 'background:#6b7280;color:#fff';
  const label = status.toUpperCase();
  return (
    <span
      title={lastHeartbeatAt ? `Last heartbeat: ${lastHeartbeatAt}` : 'No heartbeat yet'}
      style={{
        padding: '2px 8px',
        borderRadius: 4,
        fontSize: 11,
        fontWeight: 700,
        letterSpacing: '0.05em',
        ...Object.fromEntries(
          style.split(';').filter(Boolean).map(s => {
            const [k, v] = s.split(':');
            return [k.trim().replace(/-([a-z])/g, (_, c: string) => c.toUpperCase()), v.trim()];
          })
        ),
      }}
    >
      {label}
    </span>
  );
}
