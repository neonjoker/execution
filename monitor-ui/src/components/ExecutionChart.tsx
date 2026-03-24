import { useEffect, useRef } from 'react';
import type { ChildOrderRecord, PriceTick } from '../types';

interface ExecutionChartProps {
  priceSeries: PriceTick[];
  ourOrders: ChildOrderRecord[];
  tcaOrders: ChildOrderRecord[] | null;
  title?: string;
}

export function ExecutionChart({
  priceSeries,
  ourOrders,
  tcaOrders,
  title = 'Execution Chart',
}: ExecutionChartProps) {
  const divRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!divRef.current) return;

    const data: object[] = [
      {
        type: 'scatter',
        mode: 'lines',
        name: 'Price',
        x: priceSeries.map((t) => t.timestamp),
        y: priceSeries.map((t) => t.price),
        line: { color: '#6b7280', width: 1.5 },
        hovertemplate: 'Time: %{x}<br>Price: ¥%{y:.4f}<extra>Price</extra>',
      },
      {
        type: 'scatter',
        mode: 'markers',
        name: 'Our Orders',
        x: ourOrders.map((o) => o.submit_time),
        y: ourOrders.map((o) => o.price),
        marker: {
          color: '#2563eb',
          size: ourOrders.map((o) => Math.max(6, Math.min(16, o.volume / 200))),
          symbol: 'circle',
          opacity: 0.8,
        },
        hovertemplate: 'Time: %{x}<br>Price: ¥%{y:.4f}<br>Qty: %{text}<extra>Our Order</extra>',
        text: ourOrders.map((o) => String(o.volume)),
      },
    ];

    if (tcaOrders && tcaOrders.length > 0) {
      data.push({
        type: 'scatter',
        mode: 'markers',
        name: 'TCA Orders',
        x: tcaOrders.map((o) => o.submit_time),
        y: tcaOrders.map((o) => o.price),
        marker: {
          color: '#dc2626',
          size: tcaOrders.map((o) => Math.max(6, Math.min(16, o.volume / 200))),
          symbol: 'diamond',
          opacity: 0.7,
        },
        hovertemplate: 'Time: %{x}<br>Price: ¥%{y:.4f}<br>Qty: %{text}<extra>TCA Order</extra>',
        text: tcaOrders.map((o) => String(o.volume)),
      });
    }

    const layout = {
      title: { text: title, font: { size: 14 } },
      xaxis: { title: { text: 'Time' }, type: 'date', tickformat: '%H:%M:%S' },
      yaxis: { title: { text: 'Price (¥)' }, fixedrange: false },
      showlegend: true,
      legend: { x: 0, y: 1, bgcolor: 'rgba(255,255,255,0.8)' },
      margin: { t: 40, b: 40, l: 60, r: 20 },
      autosize: true,
    };

    // @ts-ignore — plotly.js dist bundle has no subpath typings
    import('plotly.js/dist/plotly').then((mod: any) => {
      const Plotly: typeof import('plotly.js') = mod.default ?? mod;
      Plotly.react(divRef.current!, data as Plotly.Data[], layout as Partial<Plotly.Layout>);
    });
  }, [priceSeries, ourOrders, tcaOrders, title]);

  const hasTcaUnavailable = !tcaOrders || tcaOrders.length === 0;

  return (
    <div style={{ marginBottom: 24 }}>
      <div ref={divRef} style={{ width: '100%', height: 400 }} />
      {hasTcaUnavailable && (
        <div style={{ textAlign: 'center', color: '#9ca3af', fontSize: 12, marginTop: 4, fontStyle: 'italic' }}>
          TCA data unavailable for this parent order
        </div>
      )}
    </div>
  );
}
