import { useEffect, useRef, useState } from 'react';
import { Camera } from 'lucide-react';
import { api } from './api';

type CameraStatus = {configured: boolean; source: string; available: boolean; error: string | null};

/** Display the lab camera with explicit opt-in and freshness; never access the browser's webcam. */
export function CameraPanel() {
  const [status, setStatus] = useState<CameraStatus | null>(null);
  const [watching, setWatching] = useState(false);
  const [floating, setFloating] = useState(false);
  const [image, setImage] = useState('');
  const [capturedAt, setCapturedAt] = useState<number | null>(null);
  const [receivedAt, setReceivedAt] = useState(0);
  const [now, setNow] = useState(Date.now);
  const [error, setError] = useState('');
  const imageURL = useRef('');
  const fresh = watching && now - receivedAt < 3000;
  useEffect(() => {const timer = setInterval(() => setNow(Date.now()), 500); return () => clearInterval(timer);}, []);
  useEffect(() => { api<CameraStatus>('/camera/status').then(setStatus).catch(error => setError(error.message)); }, []);
  // Lease renewal ends on navigation/hidden pages; revoke old browser images to keep memory bounded.
  useEffect(() => {
    if (!watching) return;
    let disposed = false;
    let activeAbort: AbortController | undefined;
    let timer: ReturnType<typeof setTimeout>;
    /** Fetch sequential JPEG frames; failures replace the image with an unavailable state, never a frozen live view. */
    async function poll() {
      if (disposed) return;
      if (!document.hidden) {
        const abort = new AbortController();
        activeAbort = abort;
        const timeout = setTimeout(() => abort.abort(), 5000);
        try {
          const response = await fetch('/api/camera/frame.jpg', {cache: 'no-store', signal: abort.signal});
          if (!response.ok) {
            const body = await response.json().catch(() => ({}));
            throw new Error(body.detail || 'Camera preview unavailable.');
          }
          const captured = Number(response.headers.get('X-Capture-Time')) * 1000;
          if (!Number.isFinite(captured) || captured <= 0) throw new Error('Camera timestamp is unavailable.');
          const blob = await response.blob();
          if (disposed) return;
          if (imageURL.current) URL.revokeObjectURL(imageURL.current);
          imageURL.current = URL.createObjectURL(blob);
          setImage(imageURL.current); setCapturedAt(captured); setReceivedAt(Date.now()); setNow(Date.now()); setError('');
        } catch (error) {
          if (!disposed) {setError((error as Error).message); setImage('');}
        } finally {clearTimeout(timeout);}
      }
      if (!disposed) timer = setTimeout(poll, 200);
    }
    poll();
    return () => {disposed = true; activeAbort?.abort(); clearTimeout(timer);};
  }, [watching]);
  useEffect(() => () => {if (imageURL.current) URL.revokeObjectURL(imageURL.current);}, []);
  /** Start or stop this viewer; neither action changes S-EYE acquisition or motor outputs. */
  async function toggle() {
    try {
      setError('');
      if (watching) {setWatching(false); await api('/camera/stop', {method: 'POST'});}
      else {await api('/camera/start', {method: 'POST'}); setWatching(true);}
    } catch (error) {setError((error as Error).message);}
  }
  return <section className={`card camera-panel ${floating ? 'floating' : ''}`}>
    <div className="panel-heading"><h2><Camera size={18}/> Lab camera · H1600 Cam</h2><div className="camera-actions"><button className="button secondary" disabled={!status?.configured} onClick={() => setFloating(value => !value)}>{floating ? 'Dock preview' : 'Float preview'}</button><button className="button secondary" disabled={!status?.configured} onClick={toggle}>{watching ? 'Stop camera preview' : 'Start camera preview'}</button></div></div>
    <p className="section-description">Live lab camera · up to 5 frames/s. Keep S-EYE closed during direct preview; stop the preview before reopening it. The preview pauses while this page is hidden.</p>
    <div className="camera-view">{image && !error ? <img src={image} alt={fresh ? 'Live H1600 camera view of the AFM stage' : 'Last lab camera frame'}/> : <div className="camera-placeholder"><Camera size={30}/><span>{error || (status?.configured ? 'Start the preview to see the AFM stage.' : 'The camera preview bridge is not configured on this server.')}</span></div>}</div>
    <p className="section-description" role="status">{watching && image && !error ? fresh ? 'Live preview' : 'Stale preview · waiting for a fresh frame' : watching ? 'Waiting for camera' : 'Preview stopped'}{capturedAt && image ? ` · captured ${new Date(capturedAt).toLocaleTimeString()}` : ''}. Camera observation does not measure nanometre displacement.</p>
  </section>;
}
