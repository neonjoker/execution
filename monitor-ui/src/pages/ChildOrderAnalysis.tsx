import { useEffect, useState, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { ParentOrderSelector } from '../components/ParentOrderSelector';
import { ExecutionChart } from '../components/ExecutionChart';
import { ProgressChart } from '../components/ProgressChart';
import { fetchParentOrders, fetchAnalysis } from '../services/api';
import type { AnalysisResponse, ParentOrderSummary } from '../types';

export function ChildOrderAnalysis() {
  const { runId } = useParams<{ runId: string }>();
  const navigate = useNavigate();

  const [parentOrders, setParentOrders] = useState<ParentOrderSummary[]>([]);
  const [selectedOrderId, setSelectedOrderId] = useState<string | null>(null);
  const [analysis, setAnalysis] = useState<AnalysisResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [analysisError, setAnalysisError] = useState<string | null>(null);

  const loadAnalysis = useCallback((orderId: string) => {
    if (!runId) return;
    setAnalysisLoading(true);
    setAnalysisError(null);
    fetchAnalysis(orderId, runId)
      .then((data) => {
        setAnalysis(data);
        setAnalysisLoading(false);
      })
      .catch((err) => {
        setAnalysisError(err instanceof Error ? err.message : String(err));
        setAnalysisLoading(false);
      });
  }, [runId]);

  useEffect(() => {
    if (!runId) return;
    setLoading(true);
    setError(null);
    fetchParentOrders(runId)
      .then((data) => {
        const orders: ParentOrderSummary[] = data.parent_orders ?? [];
        setParentOrders(orders);
        if (orders.length > 0) {
          const firstId = orders[0].parent_order_id;
          setSelectedOrderId(firstId);
          loadAnalysis(firstId);
        }
        setLoading(false);
      })
      .catch((err) => {
        setError(`Failed to load parent orders: ${err instanceof Error ? err.message : String(err)}`);
        setLoading(false);
      });
  }, [runId, loadAnalysis]);

  const handleSelect = useCallback(
    (orderId: string) => {
      setSelectedOrderId(orderId);
      loadAnalysis(orderId);
    },
    [loadAnalysis],
  );

  const handlePrevious = useCallback(() => {
    const idx = parentOrders.findIndex((o) => o.parent_order_id === selectedOrderId);
    if (idx > 0) {
      const prevId = parentOrders[idx - 1].parent_order_id;
      setSelectedOrderId(prevId);
      loadAnalysis(prevId);
    }
  }, [parentOrders, selectedOrderId, loadAnalysis]);

  const handleNext = useCallback(() => {
    const idx = parentOrders.findIndex((o) => o.parent_order_id === selectedOrderId);
    if (idx >= 0 && idx < parentOrders.length - 1) {
      const nextId = parentOrders[idx + 1].parent_order_id;
      setSelectedOrderId(nextId);
      loadAnalysis(nextId);
    }
  }, [parentOrders, selectedOrderId, loadAnalysis]);

  const currentIndex = parentOrders.findIndex((o) => o.parent_order_id === selectedOrderId);
  const isFirst = currentIndex <= 0;
  const isLast = currentIndex >= parentOrders.length - 1;

  if (loading) {
    return (
      <div style={{ padding: 24, fontFamily: 'system-ui, sans-serif' }}>
        Loading parent orders…
      </div>
    );
  }

  if (error) {
    return (
      <div style={{ padding: 24, fontFamily: 'system-ui, sans-serif' }}>
        <div style={{ color: '#dc2626', marginBottom: 12 }}>{error}</div>
        <button onClick={() => navigate('/')}>← Back to Dashboard</button>
      </div>
    );
  }

  if (parentOrders.length === 0) {
    return (
      <div style={{ padding: 24, fontFamily: 'system-ui, sans-serif' }}>
        <div style={{ marginBottom: 12 }}>No parent orders found for this run.</div>
        <button onClick={() => navigate('/')}>← Back to Dashboard</button>
      </div>
    );
  }

  const po = analysis?.parent_order;

  return (
    <div style={{ padding: 24, maxWidth: 1400, margin: '0 auto', fontFamily: 'system-ui, sans-serif' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 20 }}>
        <button
          onClick={() => navigate('/')}
          style={{
            padding: '4px 10px',
            fontSize: 12,
            border: '1px solid #d1d5db',
            borderRadius: 4,
            background: '#fff',
            cursor: 'pointer',
          }}
        >
          ← Dashboard
        </button>
        <h1 style={{ margin: 0, fontSize: 18 }}>Child-Order Analysis</h1>
        {runId && (
          <span style={{ fontSize: 12, color: '#6b7280', fontFamily: 'monospace' }}>
            {runId}
          </span>
        )}
      </div>

      <ParentOrderSelector
        parentOrders={parentOrders}
        selectedId={selectedOrderId}
        onSelect={handleSelect}
        onPrevious={handlePrevious}
        onNext={handleNext}
        isFirst={isFirst}
        isLast={isLast}
      />

      {analysisLoading && (
        <div style={{ color: '#6b7280', marginBottom: 16, fontSize: 13 }}>
          加载中…
        </div>
      )}

      {!analysisLoading && analysisError && (
        <div style={{
          background: '#fef2f2', border: '1px solid #fecaca', borderRadius: 6,
          padding: '10px 14px', marginBottom: 16, fontSize: 13, color: '#dc2626',
        }}>
          <strong>加载失败：</strong>{analysisError}
          <button
            onClick={() => selectedOrderId && loadAnalysis(selectedOrderId)}
            style={{ marginLeft: 12, fontSize: 12, cursor: 'pointer' }}
          >
            重试
          </button>
        </div>
      )}

      {!analysisLoading && analysis && (
        <>
          {po && (
            <div
              style={{
                background: '#f9fafb',
                border: '1px solid #e5e7eb',
                borderRadius: 6,
                padding: '10px 14px',
                marginBottom: 16,
                fontSize: 13,
                display: 'flex',
                gap: 20,
                flexWrap: 'wrap',
              }}
            >
              <span>
                <strong>Symbol:</strong> {po.symbol}
              </span>
              <span>
                <strong>Side:</strong>{' '}
                <span style={{ color: po.side === 1 ? '#2563eb' : '#dc2626' }}>
                  {po.side === 1 ? 'BUY' : 'SELL'}
                </span>
              </span>
              <span>
                <strong>Qty:</strong> {po.total_qty.toLocaleString()}
              </span>
              <span>
                <strong>Our orders:</strong> {analysis.our_orders.length}
              </span>
              {analysis.has_tca_data && (
                <span>
                  <strong>TCA orders:</strong> {analysis.tca_orders?.length ?? 0}
                </span>
              )}
              {!analysis.has_tca_data && analysis.tca_unavailable_reason && (
                <span style={{ color: '#9ca3af', fontStyle: 'italic' }}>
                  TCA: {analysis.tca_unavailable_reason}
                </span>
              )}
            </div>
          )}

          <ExecutionChart
            priceSeries={analysis.price_series}
            ourOrders={analysis.our_orders}
            tcaOrders={analysis.tca_orders}
            title={
              po
                ? `Execution: ${po.symbol} (${po.side === 1 ? 'BUY' : 'SELL'}) · ${po.start_time.slice(11, 19)} – ${po.end_time.slice(11, 19)}`
                : 'Execution Chart'
            }
          />

          <ProgressChart
            ourProgress={analysis.our_progress}
            tcaProgress={analysis.tca_progress}
          />
        </>
      )}
    </div>
  );
}
