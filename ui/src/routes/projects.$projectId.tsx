import { AlertDialog, Button as HeroButton, TextArea } from '@heroui/react';
import { createFileRoute, useNavigate } from '@tanstack/react-router';
import { RefreshCw, Trash2 } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Label } from '@/components/ui/label';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { useChatStore, type Chat } from '@/lib/chat-store';
import { displayName } from '@/lib/projects';
import { SEVERITIES, SEVERITY_CLASS } from '@/lib/severity';

export const Route = createFileRoute('/projects/$projectId')({ component: ProjectPage });

/** Chats saved before dates were kept still have the time of the scan they started. */
function startedAt(chat: Chat): number | undefined {
    const scanned = chat.messages.find((m) => m.scan?.job?.created_at)?.scan?.job?.created_at;
    return chat.createdAt ?? (scanned ? scanned * 1000 : undefined);
}

function ProjectPage() {
    const { projectId } = Route.useParams();
    const navigate = useNavigate();
    const projects = useChatStore((s) => s.projects);
    const chats = useChatStore((s) => s.chats);
    const select = useChatStore((s) => s.select);
    const setNotes = useChatStore((s) => s.setNotes);
    const project = projects.find((p) => p.id === projectId);

    if (!project) return <p className="px-6 text-sm text-muted-foreground">This project was deleted.</p>;

    const own = chats.filter((c) => c.projectId === projectId);
    const scanning = own.some((c) => c.pending);
    const counts = SEVERITIES.filter((severity) => project.scan?.bySeverity[severity]);

    const openChat = (id: string) => {
        select(id);
        void navigate({ to: '/' });
    };

    const newChat = () => {
        useChatStore.getState().newChat(projectId);
        void navigate({ to: '/' });
    };

    const scanAgain = () => {
        newChat();
        void useChatStore.getState().send(project.target);
    };

    const remove = () => {
        useChatStore.getState().removeProject(projectId);
        void navigate({ to: '/' });
    };

    return (
        <ScrollArea type="auto" className="h-full" viewportClassName="[&>div]:block!">
            <div className="flex w-full max-w-5xl flex-col gap-6 px-4 pb-6 sm:px-6">
                <header className="flex flex-col gap-1">
                    <div className="mb-5 flex flex-wrap items-center gap-x-8 gap-y-3">
                        <h1 className="min-w-0 break-words text-4xl font-bold tracking-tight sm:text-5xl">{displayName(project, projects)}</h1>
                        <div className="flex items-center gap-2">
                            <HeroButton size="sm" variant="outline" className="button--black h-7 gap-1.5 px-2.5 text-xs [&_svg]:size-3.5" isDisabled={scanning} onPress={scanAgain}>
                                <RefreshCw /> Scan again
                            </HeroButton>
                            <AlertDialog>
                                <HeroButton size="sm" variant="ghost" className="h-7 gap-1.5 px-2 text-xs text-destructive [&_svg]:size-3.5">
                                    <Trash2 /> Delete
                                </HeroButton>
                                <AlertDialog.Backdrop>
                                    <AlertDialog.Container>
                                        <AlertDialog.Dialog className="sm:max-w-[400px]">
                                            <AlertDialog.CloseTrigger />
                                            <AlertDialog.Header>
                                                <AlertDialog.Icon status="danger" />
                                                <AlertDialog.Heading>Delete project permanently?</AlertDialog.Heading>
                                            </AlertDialog.Header>
                                            <AlertDialog.Body>
                                                <p className="break-words">
                                                    This will permanently delete <strong>{displayName(project, projects)}</strong> and its{' '}
                                                    {own.length} {own.length === 1 ? 'session' : 'sessions'}. This action cannot be undone.
                                                </p>
                                            </AlertDialog.Body>
                                            <AlertDialog.Footer>
                                                <HeroButton slot="close" variant="tertiary">
                                                    Cancel
                                                </HeroButton>
                                                <HeroButton slot="close" variant="danger" onPress={remove}>
                                                    Delete Project
                                                </HeroButton>
                                            </AlertDialog.Footer>
                                        </AlertDialog.Dialog>
                                    </AlertDialog.Container>
                                </AlertDialog.Backdrop>
                            </AlertDialog>
                        </div>
                    </div>
                    <p className="break-all font-mono text-xs text-muted-foreground">{project.target}</p>
                    <p className="text-sm text-muted-foreground">
                        {project.scan ? `Last scan ${new Date(project.scan.at).toLocaleString()}` : 'Not scanned yet'}
                    </p>
                    {project.scan?.error && <p className="text-sm text-destructive">{project.scan.error}</p>}
                </header>

                {counts.length > 0 && (
                    <section className="flex flex-col gap-2">
                        <h2 className="text-lg font-semibold">Vulnerabilities</h2>
                        <div className="flex flex-wrap gap-2">
                            {counts.map((severity) => (
                                <Badge key={severity} className={SEVERITY_CLASS[severity]}>
                                    {project.scan?.bySeverity[severity]} {severity}
                                </Badge>
                            ))}
                        </div>
                    </section>
                )}

                <div className="flex flex-col gap-2">
                    <Label htmlFor="notes">Notes for the assistant</Label>
                    <TextArea
                        id="notes"
                        rows={3}
                        maxLength={2000}
                        placeholder="For example: public API, handles payments"
                        className="w-full max-w-md"
                        value={project.notes}
                        onChange={(event) => setNotes(projectId, event.target.value)}
                    />
                </div>

                {own.length > 0 && (
                    <section className="flex flex-col gap-2">
                        <h2 className="text-lg font-semibold">Sessions</h2>
                        <div className="max-w-md">
                            {/* Narrow windows drop the message count so the name keeps room. */}
                            <Table className="table-fixed text-center">
                                <TableHeader className="[&_th]:h-9 [&_th]:px-2">
                                    <TableRow>
                                        <TableHead className="w-1/2 text-center sm:w-[32%]">Name</TableHead>
                                        <TableHead className="hidden w-[24%] text-center sm:table-cell">Messages</TableHead>
                                        <TableHead className="w-1/2 text-center sm:w-[44%]">Started</TableHead>
                                    </TableRow>
                                </TableHeader>
                                <TableBody>
                                    {own.map((chat) => ({ chat, started: startedAt(chat) })).map(({ chat, started }) => (
                                        // The button in the first cell is for the keyboard; the whole row takes a click.
                                        <TableRow key={chat.id} className="h-11 cursor-pointer" onClick={() => openChat(chat.id)}>
                                            <TableCell className="px-2 py-1 align-middle">
                                                <button type="button" className="block w-full truncate font-semibold">
                                                    {chat.title}
                                                </button>
                                            </TableCell>
                                            <TableCell className="hidden px-2 py-1 align-middle tabular-nums text-muted-foreground sm:table-cell">
                                                {chat.messages.length}
                                            </TableCell>
                                            <TableCell className="whitespace-nowrap px-2 py-1 align-middle text-xs text-muted-foreground">
                                                {started ? new Date(started).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '-'}
                                            </TableCell>
                                        </TableRow>
                                    ))}
                                </TableBody>
                            </Table>
                        </div>
                    </section>
                )}
            </div>
        </ScrollArea>
    );
}
