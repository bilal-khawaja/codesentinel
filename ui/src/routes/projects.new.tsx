import { Button, Input } from '@heroui/react';
import { createFileRoute, useNavigate } from '@tanstack/react-router';
import { useState, type FormEvent } from 'react';
import { FolderOpen } from 'lucide-react';
import { Label } from '@/components/ui/label';
import { ScrollArea } from '@/components/ui/scroll-area';
import { SettingsPage } from '@/components/settings-page';
import { useChatStore } from '@/lib/chat-store';
import { projectName } from '@/lib/projects';
import { scanTarget } from '@/lib/scan-target';
import { api } from '@/lib/tipc-client';

export const Route = createFileRoute('/projects/new')({ component: NewProjectPage });

function NewProjectPage() {
    const navigate = useNavigate();
    const [source, setSource] = useState('');
    const [name, setName] = useState('');
    const target = scanTarget(source);

    const chooseFolder = async () => {
        const folder = await api.pickFolder();
        if (folder) setSource(folder);
    };

    const create = (event: FormEvent) => {
        event.preventDefault();
        if (!target) return;
        const { ensureProject, newChat, send } = useChatStore.getState();
        newChat(ensureProject(target, name));
        // The scan shows its progress in the chat.
        void send(target);
        void navigate({ to: '/' });
    };

    return (
        <ScrollArea type="auto" className="h-full">
            <SettingsPage title="New project" description="Scan a repository and chat about it.">
                <form className="flex flex-col gap-3" onSubmit={create}>
                    <Label htmlFor="source">GitHub URL or folder</Label>
                    <div className="flex items-center gap-2">
                        <Input
                            id="source"
                            className="w-full"
                            placeholder="https://github.com/owner/repo"
                            value={source}
                            onChange={(event) => setSource(event.target.value)}
                        />
                        <Button size="sm" variant="outline" className="button--black h-7 gap-1.5 self-center px-2.5 text-xs [&_svg]:size-3.5" onPress={() => void chooseFolder()}>
                            <FolderOpen /> Folder
                        </Button>
                    </div>
                    <Label htmlFor="name">Name</Label>
                    <Input
                        id="name"
                        className="w-full"
                        maxLength={60}
                        placeholder={target ? projectName(target) : 'Named after the repository'}
                        value={name}
                        onChange={(event) => setName(event.target.value)}
                    />
                    <Button type="submit" isDisabled={!target}>
                        Create
                    </Button>
                </form>
            </SettingsPage>
        </ScrollArea>
    );
}
