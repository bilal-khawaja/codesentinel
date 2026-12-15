import { describe, expect, test } from 'bun:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { ApiClient } from './api.client';
import { resolveApiUrl } from './config';
import { SettingsStore } from './settings.store';

const settings = { url: () => 'http://127.0.0.1:8000', key: () => 'secret' };
const answer = (status: number, body: unknown) => (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch;

describe('ApiClient', () => {
    test('sends the key and drops empty filters', async () => {
        let seen: { url: string; key: string } | undefined;
        const fetcher = (async (url: string, init: RequestInit) => {
            seen = { url, key: (init.headers as Record<string, string>)['X-API-Key'] };
            return new Response('{"total":0,"items":[]}');
        }) as unknown as typeof fetch;
        await new ApiClient(settings, fetcher).findings({ source: '', severity: 'high', limit: 5 });
        expect(seen).toEqual({ url: 'http://127.0.0.1:8000/findings?severity=high&limit=5', key: 'secret' });
    });

    test('shows the message of an API error', async () => {
        const client = new ApiClient(settings, answer(403, { error: { message: 'Folder is outside the allowed scan roots' } }));
        await expect(client.startScan({ target: 'x' })).rejects.toThrow('outside the allowed');
    });

    test('asks for a key before calling anything', async () => {
        const client = new ApiClient({ url: settings.url, key: () => null }, answer(200, []));
        await expect(client.listScans()).rejects.toThrow('No API key');
    });
});

describe('settings', () => {
    test('stores the key encrypted and keeps it when saved empty', () => {
        const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cs-ui-'));
        const crypto = {
            isEncryptionAvailable: () => true,
            encryptString: (plain: string) => Buffer.from([...plain].reverse().join('')),
            decryptString: (data: Buffer) => [...data.toString()].reverse().join(''),
        };
        new SettingsStore(() => dir, crypto).save('abc');
        const store = new SettingsStore(() => dir, crypto);
        store.save('');
        expect(store.key()).toBe('abc');
        expect(fs.readFileSync(path.join(dir, 'api-key.bin'), 'utf-8')).not.toBe('abc');
        fs.rmSync(dir, { recursive: true, force: true });
    });
});

describe('resolveApiUrl', () => {
    test('defaults to this machine and refuses plain http elsewhere', () => {
        expect(resolveApiUrl(undefined)).toBe('http://127.0.0.1:8000');
        expect(resolveApiUrl('https://api.example.com/v1/')).toBe('https://api.example.com/v1');
        expect(() => resolveApiUrl('http://api.example.com')).toThrow();
    });

    test('an unreachable server is not named in the error', async () => {
        const down = (async () => { throw new Error('ECONNREFUSED'); }) as unknown as typeof fetch;
        const error = await new ApiClient(settings, down).listScans().catch((e: Error) => e.message);
        expect(error).not.toContain('127.0.0.1');
    });
});
