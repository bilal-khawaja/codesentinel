import { describe, expect, test } from 'bun:test';
import { scanTarget } from './scan-target';

describe('scanTarget', () => {
    test('recognizes repositories and folders', () => {
        expect(scanTarget('https://github.com/owner/repo')).toBe('https://github.com/owner/repo');
        expect(scanTarget('scan github.com/owner/repo')).toBe('github.com/owner/repo');
        expect(scanTarget('"C:\\My Code\\app"')).toBe('C:\\My Code\\app');
        expect(scanTarget('/home/me/app')).toBe('/home/me/app');
    });

    test('leaves questions alone', () => {
        expect(scanTarget('is https://github.com/owner/repo safe?')).toBeNull();
        expect(scanTarget('what should I fix first?')).toBeNull();
        expect(scanTarget('/help')).toBeNull();
    });
});
