import { tipc } from '@egoist/tipc/main';
import type { ChatRequest, FindingFilters, ScanRequest, Settings, WindowAction } from '../types/api';
import type { ApiClient } from './api.client';
import type { SettingsStore } from './settings.store';

const t = tipc.create();

export function createApiRouter(
    api: ApiClient,
    store: SettingsStore,
    pickFolder: () => Promise<string | null>,
    controlWindow: (action: WindowAction) => void,
) {
    /** Questions waiting for an answer, so the window can stop one. */
    const asking = new Map<string, AbortController>();

    return t.router({
        getSettings: t.procedure.action(async (): Promise<Settings> => ({ hasKey: store.key() !== null })),
        saveSettings: t.procedure.input<{ key: string }>().action(async ({ input }) => {
            store.save(input.key);
        }),
        pickFolder: t.procedure.action(async () => pickFolder()),
        controlWindow: t.procedure.input<{ action: WindowAction }>().action(async ({ input }) => {
            controlWindow(input.action);
        }),
        chat: t.procedure.input<{ requestId: string; request: ChatRequest }>().action(async ({ input }) => {
            const controller = new AbortController();
            asking.set(input.requestId, controller);
            try {
                return await api.chat(input.request, controller.signal);
            } finally {
                asking.delete(input.requestId);
            }
        }),
        cancelChat: t.procedure.input<{ requestId: string }>().action(async ({ input }) => {
            asking.get(input.requestId)?.abort();
        }),
        cancelScan: t.procedure.input<{ id: string }>().action(async ({ input }) => {
            await api.cancelScan(input.id);
        }),
        startScan: t.procedure.input<ScanRequest>().action(async ({ input }) => api.startScan(input)),
        listScans: t.procedure.action(async () => api.listScans()),
        findings: t.procedure.input<FindingFilters>().action(async ({ input }) => api.findings(input)),
        finding: t.procedure.input<{ id: string }>().action(async ({ input }) => api.finding(input.id)),
    });
}
