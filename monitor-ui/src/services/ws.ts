import type { Run, Task } from '../types';

export type SnapshotData = { runs: Run[]; tasks: Task[] };
export type UpdateData = { type: string; data: Run | Task };

type OnSnapshot = (data: SnapshotData) => void;
type OnUpdate   = (msg: UpdateData) => void;

export function createWsConnection(
  url: string,
  onSnapshot: OnSnapshot,
  onUpdate: OnUpdate,
): () => void {
  let ws: WebSocket | null = null;
  let destroyed = false;
  let backoff = 1000;

  function connect() {
    if (destroyed) return;
    ws = new WebSocket(url);

    ws.onopen = () => {
      backoff = 1000; // reset on success
    };

    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === 'snapshot') {
          onSnapshot(msg.data as SnapshotData);
        } else {
          onUpdate(msg as UpdateData);
        }
      } catch {
        // ignore malformed messages
      }
    };

    ws.onerror = () => {
      ws?.close();
    };

    ws.onclose = () => {
      if (!destroyed) {
        setTimeout(connect, Math.min(backoff, 30_000));
        backoff = Math.min(backoff * 2, 30_000);
      }
    };
  }

  connect();

  return () => {
    destroyed = true;
    ws?.close();
  };
}
