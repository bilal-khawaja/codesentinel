import type { Severity } from '../types/api';

/** One project per repository or folder. Chats belong to it and are about its code. */
export interface Project {
    id: string;
    /** Identity of the source: two ways of writing the same repository give the same key. */
    key: string;
    /** What to hand the API to scan it again. */
    target: string;
    name: string;
    /** Path prefix of its files in the graph, known once a scan has finished. */
    prefix?: string;
    /** What the user says about the project, sent with each question. */
    notes: string;
    scan?: {
        jobId: string | null;
        at: number;
        /** Why the last scan failed, or what went wrong in it. */
        error: string | null;
        /** Open findings by severity when the scan ended. */
        bySeverity: Partial<Record<Severity, number>>;
    };
}

const GITHUB = /^(?:https?:\/\/)?(?:www\.)?github\.com\/([^/\s]+)\/([^/\s?#]+)/i;

export function projectKey(target: string): string {
    const github = GITHUB.exec(target);
    if (github) return `${github[1]}/${github[2].replace(/\.git$/i, '')}`.toLowerCase();
    // Windows paths are not case sensitive and take either slash.
    return target.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase();
}

export function projectName(target: string): string {
    const github = GITHUB.exec(target);
    const last = github ? github[2] : (target.replace(/[\\/]+$/, '').split(/[\\/]/).pop() ?? target);
    return last.replace(/\.(git|zip)$/i, '') || target;
}

/** The name, with the owner or folder above it when another project has the same one. */
export function displayName(project: Project, all: Project[]): string {
    const same = all.some((p) => p.id !== project.id && p.name.toLowerCase() === project.name.toLowerCase());
    const parent = project.key.split('/').at(-2);
    return same && parent ? `${parent}/${project.name}` : project.name;
}

export function newProject(target: string, name?: string): Project {
    return { id: crypto.randomUUID(), key: projectKey(target), target, name: name?.trim() || projectName(target), notes: '' };
}
