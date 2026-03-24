import type { ParentOrderSummary } from '../types';

interface ParentOrderSelectorProps {
  parentOrders: ParentOrderSummary[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onPrevious: () => void;
  onNext: () => void;
  isFirst: boolean;
  isLast: boolean;
}

const btnStyle = (disabled: boolean): React.CSSProperties => ({
  padding: '6px 14px',
  borderRadius: 4,
  border: '1px solid #d1d5db',
  background: disabled ? '#f3f4f6' : '#fff',
  color: disabled ? '#9ca3af' : '#111827',
  cursor: disabled ? 'not-allowed' : 'pointer',
  fontSize: 13,
});

export function ParentOrderSelector({
  parentOrders,
  selectedId,
  onSelect,
  onPrevious,
  onNext,
  isFirst,
  isLast,
}: ParentOrderSelectorProps) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 20 }}>
      <button onClick={onPrevious} disabled={isFirst} style={btnStyle(isFirst)}>
        ← Prev
      </button>

      <select
        value={selectedId ?? ''}
        onChange={(e) => onSelect(e.target.value)}
        style={{
          flex: 1,
          padding: '6px 8px',
          fontSize: 13,
          border: '1px solid #d1d5db',
          borderRadius: 4,
        }}
      >
        {parentOrders.length === 0 && (
          <option value="">No parent orders</option>
        )}
        {parentOrders.map((order) => (
          <option key={order.parent_order_id} value={order.parent_order_id}>
            {order.symbol} | {order.side === 1 ? 'BUY' : 'SELL'} | {order.total_qty} shares |{' '}
            {order.start_time.slice(11, 19)} – {order.end_time.slice(11, 19)}
          </option>
        ))}
      </select>

      <button onClick={onNext} disabled={isLast} style={btnStyle(isLast)}>
        Next →
      </button>

      <span style={{ fontSize: 12, color: '#6b7280', whiteSpace: 'nowrap' }}>
        {selectedId
          ? `${parentOrders.findIndex((o) => o.parent_order_id === selectedId) + 1} / ${parentOrders.length}`
          : `0 / ${parentOrders.length}`}
      </span>
    </div>
  );
}
