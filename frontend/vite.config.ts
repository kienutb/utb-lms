import path from 'node:path';
import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig, type Plugin } from 'vite';

const LOOPBACK_ADDRESSES = new Set(['127.0.0.1', '::1', '::ffff:127.0.0.1']);

function isLoopback(remoteAddress: string | undefined): boolean {
  if (!remoteAddress) return false;
  return LOOPBACK_ADDRESSES.has(remoteAddress);
}

/**
 * H06: When Vite is explicitly exposed on LAN (`-EnableLanMobile`), block all
 * lecturer `/api/*` endpoints from non-loopback devices; allow only `/api/v1/mobile/*`.
 */
function lanMobileOnlyGuard(): Plugin {
  return {
    name: 'utb-lan-mobile-only-guard',
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const url = req.url ?? '';
        const isApiRequest = url === '/api' || url.startsWith('/api/') || url.startsWith('/api?');
        if (!isApiRequest) {
          next();
          return;
        }
        const isMobileRoute =
          url === '/api/v1/mobile' ||
          url.startsWith('/api/v1/mobile/') ||
          url.startsWith('/api/v1/mobile?');
        if (isMobileRoute || isLoopback(req.socket.remoteAddress)) {
          next();
          return;
        }
        res.statusCode = 403;
        res.setHeader('Content-Type', 'application/json; charset=utf-8');
        res.end(
          JSON.stringify({
            ok: false,
            error: {
              code: 'LAN_FORBIDDEN',
              message:
                'API giảng viên chỉ cho phép truy cập từ máy cục bộ (loopback). Thiết bị LAN chỉ truy cập được /api/v1/mobile/*.',
            },
          }),
        );
      });
    },
  };
}

const backendPort = process.env.VITE_BACKEND_PORT || process.env.BACKEND_PORT || '8000';
const frontendPort = Number(process.env.VITE_FRONTEND_PORT || process.env.FRONTEND_PORT || '5173');
const devHost = process.env.VITE_HOST || '127.0.0.1';

export default defineConfig({
  plugins: [react(), tailwindcss(), lanMobileOnlyGuard()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    host: devHost,
    port: Number.isFinite(frontendPort) ? frontendPort : 5173,
    proxy: {
      '/api': {
        target: `http://127.0.0.1:${backendPort}`,
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: true,
  },
});
