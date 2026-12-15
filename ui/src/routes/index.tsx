import { useEffect, useRef } from 'react';
import { createFileRoute } from '@tanstack/react-router';
import { FolderOpen, X } from 'lucide-react';
import { ComposingOrb } from '@/components/composing-orb';
import { AgentSteps, Researching, ScanSteps } from '@/components/agent-steps';
import { FindingsBlock } from '@/components/findings-block';
import { MarkdownRenderer } from '@/components/markdown-renderer';
import { PromptInputBox } from '@/components/ui/ai-prompt-box';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Spinner } from '@/components/ui/spinner';
import { isActive, useChatStore, type Message } from '@/lib/chat-store';
import { MODELS } from '@/lib/models';
import { api } from '@/lib/tipc-client';
import { useThemeSetting } from '@/lib/use-theme-setting';
import { cn } from '@/lib/utils';

export const Route = createFileRoute('/')({ component: ChatPage });

const TOOL_CLASS = 'flex h-8 max-lg:h-7 items-center gap-1 rounded-full border px-2 text-xs transition-all duration-200 motion-safe:enabled:hover:scale-105';

function Reply({ message }: { message: Message }) {
    const { scan } = message;

    if (scan && isActive(scan.job)) {
        return <ScanSteps job={scan.job} />;
    }
    return (
        <div className="flex flex-col gap-3 text-sm">
            {message.steps && <AgentSteps steps={message.steps} />}
            {scan?.job?.result && <ScanSteps job={scan.job} />}
            <MarkdownRenderer content={message.content} className="max-w-3xl break-words" />
            {scan?.jobId && scan.job?.result && (
                <div className="mx-auto w-full max-w-3xl">
                    <FindingsBlock source={scan.job.result.prefix} jobId={scan.jobId} />
                </div>
            )}
        </div>
    );
}

function ChatPage() {
    const chat = useChatStore((s) => s.chats.find((c) => c.id === s.activeId));
    const model = useChatStore((s) => s.model);
    const setModel = useChatStore((s) => s.setModel);
    const send = useChatStore((s) => s.send);
    const stop = useChatStore((s) => s.stop);
    const project = useChatStore((s) => s.projects.find((p) => p.id === chat?.projectId));
    const chats = useChatStore((s) => s.chats);
    const select = useChatStore((s) => s.select);
    const remove = useChatStore((s) => s.remove);
    const end = useRef<HTMLDivElement>(null);
    // Passed to the orb: left to itself it follows the system theme when the app is light.
    const [theme] = useThemeSetting();
    const last = chat?.messages.at(-1);
    const scanning = !!last?.scan && isActive(last.scan.job);
    // A project with nothing asked yet: the input sits mid-page, earlier chats under it.
    const landing = !!project && !chat?.messages.length;
    const past = landing ? chats.filter((c) => c.projectId === project.id && c.messages.length) : [];

    useEffect(() => {
        end.current?.scrollIntoView({ block: 'end' });
    }, [chat?.id, chat?.messages.length, chat?.pending]);

    const scanFolder = async () => {
        const folder = await api.pickFolder();
        if (folder) await send(folder);
    };

    return (
        // Radix lays the content out as a table, which would let long lines widen the chat.
        <ScrollArea type="auto" className="h-full" viewportClassName="[&>div]:flex! [&>div]:min-h-full [&>div]:flex-col">
            {!chat?.messages.length ? (
                <div className={cn('flex flex-1 flex-col items-center gap-2 px-6 text-center', landing ? 'justify-end pb-4' : 'justify-center')}>
                    <ComposingOrb size={128} dark={theme === 'dark'} />
                    <h1 className="text-2xl font-semibold tracking-tight">
                        {project ? `Ask about ${project.name}` : 'Scan a repository, then ask about it'}
                    </h1>
                    {!project && <p className="text-sm text-muted-foreground">Paste a GitHub URL, or pick a folder below.</p>}
                </div>
            ) : (
                <div className="mx-auto w-full max-w-4xl flex-1 space-y-3 px-6 pt-24 pb-4 max-lg:px-3">
                    {chat.messages.map((message, index) =>
                        message.role === 'user' ? (
                            <div key={index} className="flex justify-end">
                                <span className="max-w-[75%] whitespace-pre-wrap rounded-2xl bg-muted px-4 py-2 text-sm [overflow-wrap:anywhere]">
                                    {message.content}
                                </span>
                            </div>
                        ) : (
                            <Reply key={index} message={message} />
                        ),
                    )}
                    {chat.pending && !scanning && (
                        <Researching />
                    )}
                    {chat.error && <p className="text-sm text-destructive">{chat.error}</p>}
                </div>
            )}
            {/* Sticky, so the chat scrolls underneath and the last message still clears it. */}
            <div className={cn('pointer-events-none mx-auto w-full max-w-2xl px-6 pb-4 max-lg:max-w-md max-lg:px-3 max-lg:pb-3', !landing && 'sticky bottom-0')}>
                <div className="pointer-events-auto">
                    <PromptInputBox
                        onSend={(text) => void send(text)}
                        isLoading={chat?.pending}
                        onStop={chat && (() => void stop(chat.id))}
                        placeholder={project ? `Ask about ${project.name}...` : 'Paste a GitHub URL, or ask a question...'}
                        models={MODELS}
                        model={model}
                        onModelChange={setModel}
                        tools={
                            <button
                                type="button"
                                className={cn(TOOL_CLASS, 'border-transparent text-muted-foreground hover:text-foreground disabled:opacity-30')}
                                disabled={chat?.pending}
                                onClick={() => void scanFolder()}
                            >
                                <FolderOpen className="size-4" /> Scan folder
                            </button>
                        }
                    />
                </div>
            </div>
            {landing && (
                <div className="mx-auto w-full max-w-2xl flex-1 px-6 pb-6 max-lg:max-w-md max-lg:px-3">
                    {past.length > 0 && (
                        <ul className="flex flex-col gap-1" aria-label="Earlier chats">
                            {past.map((c) => (
                                <li key={c.id} className="flex items-center gap-2 rounded-md pr-2 hover:bg-muted">
                                    <button type="button" className="min-w-0 flex-1 truncate px-3 py-2 text-left text-sm" onClick={() => select(c.id)}>
                                        {c.messages[0].content}
                                    </button>
                                    <button
                                        type="button"
                                        aria-label={`Delete ${c.title}`}
                                        className="text-muted-foreground hover:text-destructive"
                                        onClick={() => remove(c.id)}
                                    >
                                        <X className="size-3.5" />
                                    </button>
                                </li>
                            ))}
                        </ul>
                    )}
                </div>
            )}
            <div ref={end} />
        </ScrollArea>
    );
}
