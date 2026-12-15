import type { ChatRequest, ChatResponse, FindingDetail, FindingFilters, FindingPage, Job, ScanRequest } from '../types/api';

export interface ApiSettings {
    url(): string;
    key(): string | null;
}

/** HTTP client for the CodeSentinel API. Runs in the main process, so the key never reaches the renderer. */
export class ApiClient {
    constructor(
        private readonly settings: ApiSettings,
        private readonly fetcher: typeof fetch = fetch,
    ) {}

    startScan(request: ScanRequest): Promise<Job> {
        return this.request('/scans', { method: 'POST', body: JSON.stringify(request) });
    }

    cancelScan(id: string): Promise<null> {
        return this.request(`/scans/${encodeURIComponent(id)}`, { method: 'DELETE' });
    }

    listScans(): Promise<Job[]> {
        return this.request('/scans');
    }

    findings(filters: FindingFilters): Promise<FindingPage> {
        const query = new URLSearchParams();
        for (const [name, value] of Object.entries(filters)) {
            if (value !== undefined && value !== '') query.set(name, String(value));
        }
        return this.request(`/findings?${query}`);
    }

    finding(id: string): Promise<FindingDetail> {
        return this.request(`/findings/${encodeURIComponent(id)}`);
    }

    chat(request: ChatRequest, signal?: AbortSignal): Promise<ChatResponse> {
        // An answer takes several model calls and graph lookups.
        return this.request('/chat', { method: 'POST', body: JSON.stringify(request), signal }, 180_000);
    }

    private async request<T>(path: string, init: RequestInit = {}, timeoutMs = 20_000): Promise<T> {
        const key = this.settings.key();
        if (!key) throw new Error('No API key yet: add it in Settings');
        let response: Response;
        try {
            response = await this.fetcher(this.settings.url() + path, {
                ...init,
                headers: { 'Content-Type': 'application/json', 'X-API-Key': key },
                signal: init.signal
                    ? AbortSignal.any([init.signal, AbortSignal.timeout(timeoutMs)])
                    : AbortSignal.timeout(timeoutMs),
                redirect: 'error',
            });
        } catch {
            throw new Error('Cannot reach the CodeSentinel server. Try again shortly.');
        }
        const body = await response.json().catch(() => null);
        if (!response.ok) throw new Error(body?.error?.message ?? `The API answered ${response.status}`);
        return body as T;
    }
}
