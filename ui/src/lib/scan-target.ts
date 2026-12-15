/** A message that is just a GitHub URL or a folder path (optionally after "scan") starts a scan. */
export function scanTarget(text: string): string | null {
    const target = text.trim().replace(/^scan\s+/i, '').replace(/^"(.*)"$/, '$1');
    if (target.includes('\n')) return null;
    const github = /^(https?:\/\/)?(www\.)?github\.com\/[^/\s]+\/[^\s?#]+$/i.test(target);
    const windows = /^[a-z]:[\\/]/i.test(target);
    const posix = /^\/[^/]+\/./.test(target);
    return github || windows || posix ? target : null;
}
