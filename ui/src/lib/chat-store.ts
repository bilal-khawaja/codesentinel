import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { ChatMessage, ChatStep, Job } from '@/types/api';
import { api, errorText } from './tipc-client';
import { MODELS } from './models';
import { scanTarget } from './scan-target';
import { toProjects } from './chat-migration';
import { newProject, projectKey, type Project } from './projects';

/** The API takes a bounded history, so only the latest messages go with a question. */
const HISTORY_LIMIT = 20;
const MESSAGE_LIMIT = 20_000;
const POLL_MS = 2000;
const POLL_FAILURES = 5;

/** The question each chat is waiting on. Removed by stop(), which tells send() to drop the outcome. */
const asking = new Map<string, string>();

export interface Message extends ChatMessage {
    /** What the agent looked up before answering. */
    steps?: ChatStep[];
    /** Set on the reply to a scan request. */
    scan?: { jobId: string | null; job: Job | null };
}

export interface Chat {
    id: string;
    title: string;
    messages: Message[];
    pending: boolean;
    error: string | null;
    /** The project this chat is about. Unset until a repository is scanned in it. */
    projectId?: string;
    /** Unset on chats saved before dates were kept. */
    createdAt?: number;
}

interface ChatState {
    chats: Chat[];
    projects: Project[];
    activeId: string | null;
    model: string;
    setModel: (model: string) => void;
    select: (id: string | null) => void;
    remove: (id: string) => void;
    /** The project of a source, made now if there is none. */
    ensureProject: (target: string, name?: string) => string;
    /** An empty chat in a project, made the active one. */
    newChat: (projectId: string) => void;
    setNotes: (projectId: string, notes: string) => void;
    /** Removes the project and its chats. Findings stay in the graph. */
    removeProject: (id: string) => void;
    /** Lives here, not in the page: scans and answers still arrive if the page is left. */
    send: (text: string) => Promise<void>;
    /** Stops the running scan or question of a chat. */
    stop: (id: string) => Promise<void>;
}

export const isActive = (job: Job | null) => !job || job.status === 'queued' || job.status === 'running';

function summary(job: Job): string {
    const { result } = job;
    if (!result) return `Scan of ${job.target} failed: ${job.error ?? 'unknown error'}`;
    const counts = Object.entries(result.by_severity).map(([severity, count]) => `${count} ${severity}`);
    return [
        `Scanned **${result.source}**: ${result.files} files, ${result.reviewed} reviewed, ${result.already_reviewed} already reviewed, ` +
            `${result.rules_only ? `${result.rules_only} pattern-checked only, ` : ''}${result.failed} failed. ${result.tokens.toLocaleString()} tokens (about $${result.cost_usd.toFixed(4)}).`,
        counts.length ? `Open findings: ${counts.join(', ')}.` : 'No open findings. This does not prove the code is safe.',
        result.budget_exhausted ? 'Token budget reached: scan again to review the rest.' : '',
        result.dependencies || result.unpinned_dependencies
            ? `Dependencies: ${result.dependencies ?? 0} checked, ${result.unpinned_dependencies ?? 0} skipped (no exact version).`
            : '',
        result.errors.length ? `${result.errors.length} errors, first: ${result.errors[0]}` : '',
    ]
        .filter(Boolean)
        .join('\n\n');
}

export const useChatStore = create<ChatState>()(
    persist(
        (set, get) => {
            const find = (id: string) => get().chats.find((c) => c.id === id);
            const patch = (id: string, change: (chat: Chat) => Partial<Chat>) =>
                set((s) => ({ chats: s.chats.map((c) => (c.id === id ? { ...c, ...change(c) } : c)) }));

            return {
                chats: [],
                projects: [],
                activeId: null,
                model: MODELS[0].value,
                setModel: (model) => set({ model }),
                select: (activeId) => set({ activeId }),
                remove: (id) =>
                    set((s) => ({
                        chats: s.chats.filter((c) => c.id !== id),
                        activeId: s.activeId === id ? null : s.activeId,
                    })),
                ensureProject: (target, name) => {
                    const existing = get().projects.find((p) => p.key === projectKey(target));
                    if (existing) return existing.id;
                    const project = newProject(target, name);
                    set((s) => ({ projects: [...s.projects, project] }));
                    return project.id;
                },
                newChat: (projectId) => {
                    const chat: Chat = { id: crypto.randomUUID(), title: 'New chat', messages: [], pending: false, error: null, projectId, createdAt: Date.now() };
                    set((s) => ({ chats: [chat, ...s.chats], activeId: chat.id }));
                },
                setNotes: (projectId, notes) =>
                    set((s) => ({ projects: s.projects.map((p) => (p.id === projectId ? { ...p, notes } : p)) })),
                removeProject: (id) =>
                    set((s) => ({
                        projects: s.projects.filter((p) => p.id !== id),
                        chats: s.chats.filter((c) => c.projectId !== id),
                        activeId: s.chats.some((c) => c.id === s.activeId && c.projectId === id) ? null : s.activeId,
                    })),
                send: async (text) => {
                    const target = scanTarget(text);
                    const projectId = target ? get().ensureProject(target) : undefined;
                    let current = find(get().activeId ?? '');
                    // A chat stays with its project: another repository gets a chat of its own.
                    if (current?.projectId && projectId && current.projectId !== projectId) current = undefined;
                    const chatId = current?.id ?? crypto.randomUUID();
                    if (!current) {
                        const chat: Chat = { id: chatId, title: 'New chat', messages: [], pending: false, error: null, createdAt: Date.now() };
                        set((s) => ({ chats: [chat, ...s.chats] }));
                    }
                    set({ activeId: chatId });
                    patch(chatId, (c) => ({
                        title: c.messages.length ? c.title : target ? 'Scan' : text.slice(0, 40),
                        projectId: projectId ?? c.projectId,
                        messages: [...c.messages, { role: 'user', content: text }],
                        pending: true,
                        error: null,
                    }));

                    try {
                        if (target) {
                            const job = await api.startScan({ target });
                            patch(chatId, (c) => ({
                                messages: [
                                    ...c.messages,
                                    { role: 'assistant', content: `Scanning ${target}`, scan: { jobId: job.id, job } },
                                ],
                            }));
                            await follow(chatId, job.id);
                            return;
                        }
                        const chat = find(chatId)!;
                        const project = get().projects.find((p) => p.id === chat.projectId);
                        const requestId = crypto.randomUUID();
                        asking.set(chatId, requestId);
                        const { answer, steps } = await api.chat({
                            requestId,
                            request: {
                                model: get().model,
                                repo: project?.prefix,
                                notes: project?.notes.trim() || undefined,
                                messages: chat.messages
                                    .slice(-HISTORY_LIMIT)
                                    .map(({ role, content }) => ({ role, content: content.slice(0, MESSAGE_LIMIT) })),
                            },
                        });
                        if (asking.get(chatId) !== requestId) return;
                        asking.delete(chatId);
                        patch(chatId, (c) => ({
                            messages: [...c.messages, { role: 'assistant', content: answer, steps }],
                            pending: false,
                        }));
                    } catch (error) {
                        // A stopped question also ends here, and stop() has already answered for it.
                        if (!target && !asking.delete(chatId)) return;
                        if (projectId) setScan(projectId, { jobId: null, at: Date.now(), error: errorText(error), bySeverity: {} });
                        patch(chatId, () => ({ pending: false, error: errorText(error) }));
                    }
                },
                stop: async (id) => {
                    const jobId = find(id)?.messages.find((m) => m.scan && isActive(m.scan.job))?.scan?.jobId;
                    try {
                        if (jobId) {
                            // follow() sees the scan end and closes the reply.
                            await api.cancelScan({ id: jobId });
                            return;
                        }
                        const requestId = asking.get(id);
                        if (!requestId) return;
                        asking.delete(id);
                        patch(id, (c) => ({
                            messages: [...c.messages, { role: 'assistant', content: 'Stopped.' }],
                            pending: false,
                        }));
                        await api.cancelChat({ requestId });
                    } catch (error) {
                        patch(id, () => ({ error: errorText(error) }));
                    }
                },
            };
        },
        {
            name: 'codesentinel.chats',
            version: 1,
            migrate: (saved) => {
                const state = saved as ChatState;
                return { ...state, ...toProjects(state.chats) };
            },
            // A request does not survive a reload, so neither does its pending flag.
            partialize: (s) => ({
                model: s.model,
                activeId: s.activeId,
                chats: s.chats.map((c) => ({ ...c, pending: false })),
                projects: s.projects,
            }),
        },
    ),
);

/** Records a scan on its project. Projects that turn out to have the same files become one. */
function setScan(projectId: string, scan: NonNullable<Project['scan']>, prefix?: string) {
    useChatStore.setState((s) => {
        const twins = prefix ? s.projects.filter((p) => p.id !== projectId && p.prefix === prefix).map((p) => p.id) : [];
        return {
            projects: s.projects
                .filter((p) => !twins.includes(p.id))
                .map((p) => (p.id === projectId ? { ...p, scan, prefix: prefix ?? p.prefix } : p)),
            chats: s.chats.map((c) => (c.projectId && twins.includes(c.projectId) ? { ...c, projectId } : c)),
        };
    });
}

/** Polls a scan until it ends, keeping its reply in the chat up to date. */
async function follow(chatId: string, jobId: string) {
    const update = (change: (chat: Chat) => Partial<Chat>) =>
        useChatStore.setState((s) => ({ chats: s.chats.map((c) => (c.id === chatId ? { ...c, ...change(c) } : c)) }));
    const reply = (chat: Chat, content: string, job: Job | null) =>
        chat.messages.map((m) => (m.scan?.jobId === jobId ? { ...m, content, scan: { jobId, job } } : m));

    let failures = 0;
    while (useChatStore.getState().chats.some((c) => c.id === chatId)) {
        await new Promise((resolve) => setTimeout(resolve, POLL_MS));
        try {
            const job = (await api.listScans()).find((j) => j.id === jobId);
            if (!job) throw new Error('The API restarted and forgot this scan: scan again');
            failures = 0;
            if (isActive(job)) {
                update((c) => ({ messages: reply(c, `Scanning ${job.target}`, job), pending: true, error: null }));
                continue;
            }
            const { result } = job;
            const projectId = useChatStore.getState().chats.find((c) => c.id === chatId)?.projectId;
            if (projectId) {
                const error = job.error ?? result?.errors[0] ?? null;
                setScan(projectId, { jobId, at: Date.now(), error, bySeverity: result?.by_severity ?? {} }, result?.prefix);
            }
            update((c) => ({ messages: reply(c, summary(job), job), pending: false }));
            return;
        } catch (error) {
            const message = errorText(error);
            if (++failures < POLL_FAILURES && !message.startsWith('The API restarted')) continue;
            update((c) => ({ messages: reply(c, `Scan stopped: ${message}`, null).map(settle), pending: false }));
            return;
        }
    }
}

/** Drops the job from a reply that will not be followed any more. */
const settle = (m: Message): Message => (m.scan && isActive(m.scan.job) ? { role: m.role, content: m.content } : m);

// Scans keep running on the server while the app is closed or reloaded.
for (const chat of useChatStore.getState().chats) {
    const running = chat.messages.find((m) => m.scan?.jobId && isActive(m.scan.job));
    if (running?.scan?.jobId) void follow(chat.id, running.scan.jobId);
}
