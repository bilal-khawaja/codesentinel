/** The API key goes with every request, so only https may leave this machine. */
export function resolveApiUrl(configured: string | undefined): string {
    // Unset in development: the API started by `just serve`.
    const url = new URL(configured || 'http://127.0.0.1:8000');
    const local = ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname);
    if (url.protocol !== 'https:' && !(url.protocol === 'http:' && local)) {
        throw new Error('VITE_API_URL must use https');
    }
    return url.origin + url.pathname.replace(/\/+$/, '');
}

/** Fixed when the app is built: set VITE_API_URL for a production server. Never typed or shown in the app. */
export const API_URL = resolveApiUrl(import.meta.env.VITE_API_URL);
