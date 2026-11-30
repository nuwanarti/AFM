import { useEffect, useState } from 'react';
import type { Live } from './types';

/**
 * Send a typed JSON request to the local Python API. Convert FastAPI validation details
 * and application errors into readable exceptions; successful responses are parsed as the
 * requested TypeScript type.
 */
export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`/api${path}`, { ...options, headers: { 'Content-Type': 'application/json', ...options.headers } });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    const detail = payload.detail;
    throw new Error(Array.isArray(detail) ? detail.map((x: {loc: string[]; msg: string}) => `${x.loc.slice(1).join('.')}: ${x.msg}`).join(' · ') : detail || `Request failed (${response.status})`);
  }
  return response.json();
}

/**
 * Maintain the latest acquisition snapshot and service-connection status. Prefer live
 * WebSocket updates, reconnect closed sockets, and poll HTTP when the stream is stale.
 * Cleanup cancels timers and closes the browser socket without stopping the Python
 * acquisition worker.
 */
export function useLive() {
  const [live, setLive] = useState<Live | null>(null);
  const [connected, setConnected] = useState(false);
  // Own the socket and polling timers for the component lifetime; disposal stops observation only.
  useEffect(() => {
    let disposed = false, socket: WebSocket | undefined, retry: ReturnType<typeof setTimeout>;
    let lastMessage = 0;
    /**
     * Fetch /live only when no WebSocket message arrived within 1.5 seconds. Update the
     * shared snapshot or mark the service unavailable; do nothing after hook disposal.
     */
    const poll = async () => {
      if (disposed || Date.now() - lastMessage < 1500) return;
      try { const snapshot = await api<Live>('/live'); if (!disposed) { setLive(snapshot); setConnected(true); } }
      catch { if (!disposed) setConnected(false); }
    };
    /**
     * Open the live WebSocket, apply incoming JSON snapshots, schedule reconnection 1.8
     * seconds after closure and close on transport error. It controls observation only,
     * not acquisition execution.
     */
    const connect = () => {
      if (disposed) return;
      socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/live/ws`);
      // Every server snapshot replaces the browser view and refreshes the stream freshness clock.
      socket.onmessage = event => { if (!disposed) { lastMessage = Date.now(); setLive(JSON.parse(event.data)); setConnected(true); } };
      // Schedule one reconnect attempt unless this hook has already been unmounted.
      socket.onclose = () => { if (!disposed) { setConnected(false); retry = setTimeout(connect, 1800); } };
      // Close a failed socket so the same onclose reconnection path handles recovery.
      socket.onerror = () => socket?.close();
    };
    poll(); connect();
    const fallback = setInterval(poll, 2000);
    // Remove browser resources; deliberately leave the backend scan worker running.
    return () => { disposed = true; clearTimeout(retry); clearInterval(fallback); socket?.close(); };
  }, []);
  return { live, connected };
}
