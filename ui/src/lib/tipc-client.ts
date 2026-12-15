import { createClient } from '@egoist/tipc/renderer';
import type { AppRouter } from '../main';

const client = createClient<AppRouter>({ ipcInvoke: window.ipc.invoke });

export const api = client.api;

/** Electron wraps errors thrown in the main process: keep only the message itself. */
export function errorText(error: unknown): string {
    const message = error instanceof Error ? error.message : String(error);
    return message.replace(/^Error invoking remote method '[^']+': (Error: )?/, '');
}
