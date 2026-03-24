import { useEffect, useRef } from 'react';
import type { ExecutionProgressPoint } from '../types';

interface ProgressChartProps {
  ourProgress: ExecutionProgressPoint[];
  tcaProgress: ExecutionProgressPoint[] | null;
  title?: string;
}

export function ProgressChart({
  ourProgress,
  tcaProgress,
  title = 'Cumulative Execution Progress',
}: ProgressChartProps) {
  const divRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!divRef.current) return;

    const data: object[] = [
      {
        type: 'scatter',
        mode: 'lines+markers',
        name: 'Our Progress',
        x: ourProgress.map((p) => p.timestamp),
        y: ourProgress.map((p) => p.cumulative_pct),
        line: { color: '#2563eb', width: 2 },
        marker: { size: 5 },
        hovertemplate: 'Time: %{x}<br>Progress: %{y:.1f}%<extra>Our Progress</extra>',
      },
    ];

    if (tcaProgress && tcaProgress.length > 0) {
      data.push({
        type: 'scatter',
        mode: 'lines+markers',
        name: 'TCA Progress',
        x: tcaProgress.map((p) => p.timestamp),
        y: tcaProgress.map((p) => p.cumulative_pct),
        line: { color: '#dc2626', width: 2, dash: 'dash' },
        marker: { size: 5 },
        hovertemplate: 'Time: %{x}<br>Progress: %{y:.1f}%<extra>TCA Progress</extra>',
      });
    }

    const layout = {
      title: { text: title, font: { size: 14 } },
      xaxis: { title: { text: 'Time' }, type: 'date', tickformat: '%H:%M:%S' },
      yaxis: { title: { text: 'Cumulative Fill %' }, range: [0, 105], fixedrange: false },
      showlegend: true,
      legend: { x: 0, y: 0, bgcolor: 'rgba(255,255,255,0.8)' },
      margin: { t: 40, b: 40, l: 60, r: 20 },
      autosize: true,
    };

    // @ts-ignore — plotly.js dist bundle has no subpath typings
    import('plotly.js/dist/plotly').then((mod: any) => {
      const Plotly: typeof import('plotly.js') = mod.default ?? mod;
      Plotly.react(divRef.current!, data as Plotly.Data[], layout as Partial<Plotly.Layout>);
    });
  }, [ourProgress, tcaProgress, title]);

  const hasTcaUnavailable = !tcaProgress || tcaProgress.length === 0;

  return (
    <div style={{ marginBottom: 24 }}>
      <div ref={divRef} style={{ width: '100%', height: 300 }} />
      {hasTcaUnavailable && (
        <div style={{ textAlign: 'center', color: '#9ca3af', fontSize: 12, marginTop: 4, fontStyle: 'italic' }}>
          TCA progress data unavailable for this parent order
        </div>
      )}
    </div>
  );
}
