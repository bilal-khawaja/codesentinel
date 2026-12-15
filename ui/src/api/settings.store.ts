import fs from 'node:fs';
import path from 'node:path';

import { API_URL } from './config';

/** The part of Electron's safeStorage the store needs, so tests can stand in for it. */
export interface KeyCrypto {
    isEncryptionAvailable(): boolean;
    encryptString(plain: string): Buffer;
    decryptString(encrypted: Buffer): string;
}

/** API key encrypted by the operating system. Never written unencrypted. */
export class SettingsStore {
    private memoryKey: string | null = null;

    constructor(
        private readonly directory: () => string,
        private readonly crypto: KeyCrypto,
    ) {}

    url(): string {
        return API_URL;
    }

    key(): string | null {
        if (this.memoryKey) return this.memoryKey;
        try {
            return this.crypto.decryptString(fs.readFileSync(this.file())) || null;
        } catch {
            return null;
        }
    }

    /** An empty key keeps the stored one. */
    save(key: string): void {
        if (!key) return;
        this.memoryKey = null;
        fs.rmSync(this.file(), { force: true });
        if (this.crypto.isEncryptionAvailable()) {
            fs.mkdirSync(this.directory(), { recursive: true });
            fs.writeFileSync(this.file(), this.crypto.encryptString(key), { mode: 0o600 });
        } else {
            this.memoryKey = key;
        }
    }

    private file(): string {
        return path.join(this.directory(), 'api-key.bin');
    }
}
