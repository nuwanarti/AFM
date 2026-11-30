import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  build: { rollupOptions: { input: { studio: 'index.html', manual: 'manual.html' } } },
  server: { proxy: { '/api/manual': { target: 'http://127.0.0.1:8766' }, '/api': { target: 'http://127.0.0.1:8765', ws: true } } },
});
