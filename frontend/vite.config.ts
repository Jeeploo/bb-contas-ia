import { defineConfig, loadEnv } from 'vite';
import { apiBase } from './src/api/config';
import react from '@vitejs/plugin-react';

export default defineConfig(({ command, mode }) => {
  if (command === 'build') apiBase(loadEnv(mode, '.', 'VITE_').VITE_API_URL);
  return {
    plugins: [react()],
    server: { host: '127.0.0.1', port: 5173, strictPort: true },
    clearScreen: false,
  };
});
