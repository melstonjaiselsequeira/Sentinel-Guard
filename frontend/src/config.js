// In production (Vercel), use same-origin '/api/...' unless VITE_API_URL is explicitly set.
// In local Vite dev mode, default to the local Flask server on port 5000.
export const API_BASE_URL =
  import.meta.env.VITE_API_URL ??
  (import.meta.env.PROD ? '' : 'http://localhost:5000');
