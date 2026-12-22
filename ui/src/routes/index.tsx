import { useEffect, useRef } from 'react';
import { createFileRoute } from '@tanstack/react-router';
import { FolderOpen, X } from 'lucide-react';
import { ComposingOrb } from '@/components/composing-orb';
import { ChatDock, useDockHeight } from '@/components/chat-dock';
import { AgentSteps, Researching, ScanSteps } from '@/components/agent-steps';
import { FindingsBlock } from '@/components/findings-block';
import { MarkdownRenderer } from '@/components/markdown-renderer';
import { PromptInputBox } from '@/components/ui/ai-prompt-box';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Spinner } from '@/components/ui/spinner';
import { useThemeSetting } from '@/lib/use-theme-setting';
import { isActive, useChatStore, type Message } from '@/lib/chat-store';
import { MODELS } from '@/lib/models';
import { api } from '@/lib/tipc-client';
import { cn } from '@/lib/utils';

export const Route = createFileRoute('/')({ component: ChatPage });

const TOOL_CLASS = 'flex h-7 items-center gap-1 rounded-full px-2 text-xs text-[#9CA3AF] transition-colors hover:bg-[#3A3A40] hover:text-[#D1D5DB] disabled:pointer-events-none disabled:opacity-30';

function Reply({ message }: { message: Message }) {
    const { scan } = message;

    if (scan && isActive(scan.job)) {
        return <ScanSteps job={scan.job} />;
    }
    return (
        <div className="flex flex-col gap-3 text-sm leading-normal">
            {message.steps && <AgentSteps steps={message.steps} />}
            {scan?.job?.result && <ScanSteps job={scan.job} />}
            <MarkdownRenderer content={message.content} className="break-words" />
            {scan?.jobId && scan.job?.result && (
                <FindingsBlock source={scan.job.result.prefix} jobId={scan.jobId} />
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
    const [dockRef, dockHeight] = useDockHeight();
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

    const input = (
        <PromptInputBox
            onSend={(text) => void send(text)}
            isLoading={chat?.pending}
            onStop={chat && (() => void stop(chat.id))}
            placeholder={project ? `Ask about ${project.name}...` : 'Paste a GitHub URL, or ask a question...'}
            models={MODELS}
            model={model}
            onModelChange={setModel}
            tools={
                <button type="button" className={TOOL_CLASS} disabled={chat?.pending} onClick={() => void scanFolder()}>
                    <FolderOpen className="size-4" /> Scan folder
                </button>
            }
        />
    );
    const empty = !chat?.messages.length;

    return (
        <div className="relative flex h-full min-h-0 flex-col">
            {/* Radix lays the content out as a table, which would let long lines widen the chat. */}
            <ScrollArea type="auto" className="min-h-0 flex-1" viewportClassName="[&>div]:flex! [&>div]:min-h-full [&>div]:flex-col">
                {empty ? (
                    <div className="mx-auto flex w-full max-w-[41rem] flex-1 flex-col px-4">
                        {/* The equal space above and below holds the input mid-screen, with or without earlier chats. */}
                        <div className="flex-1" />
                        <div className="flex flex-col items-center gap-3 text-center">
                            <ComposingOrb size={128} dark={theme === 'dark'} />
                            <h1 className="cursor-default select-none text-2xl font-semibold tracking-tight [text-shadow:_0_0_10px_rgba(0,0,0,0.15)]">
                                {project ? `Ask about ${project.name}` : 'What are we scanning today?'}
                            </h1>
                        </div>
                        <div className="pt-4">{input}</div>
                        <div className="flex-1 py-3">
                            {past.length > 0 && (
                                <ul className="flex flex-col gap-1" aria-label="Earlier chats">
                                    {past.map((c) => (
                                        <li key={c.id} className="flex items-center gap-2 rounded-md pr-2 hover:bg-muted/50">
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
                    </div>
                ) : (
                    <div className="p-4 sm:p-6" style={{ paddingBottom: dockHeight }}>
                        <div className="mx-auto w-full max-w-2xl space-y-6">
                            {chat?.messages.map((message, index) =>
                                message.role === 'user' ? (
                                    <div key={index} className="text-right">
                                        <span className="inline-block max-w-[75%] whitespace-pre-wrap rounded-2xl bg-blue-600 px-4 py-2 text-left text-sm text-white [overflow-wrap:anywhere]">
                                            {message.content}
                                        </span>
                                    </div>
                                ) : (
                                    <Reply key={index} message={message} />
                                ),
                            )}
                            {chat?.pending && !scanning && <Researching />}
                            {chat?.error && <p className="text-sm text-destructive">{chat.error}</p>}
                        </div>
                    </div>
                )}
                <div ref={end} />
            </ScrollArea>

            {!empty && <ChatDock ref={dockRef}>{input}</ChatDock>}
        </div>
    );
}
