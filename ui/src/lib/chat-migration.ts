import { newProject, type Project } from './projects';
import { scanTarget } from './scan-target';

interface OldChat {
    id: string;
    messages: { role: string; content: string }[];
    repo?: { source: string; prefix: string };
    projectId?: string;
}

/** Chats saved before projects existed: those about a repository move into a project for it. */
export function toProjects<T extends OldChat>(chats: T[]): { chats: T[]; projects: Project[] } {
    const projects: Project[] = [];
    const moved = chats.map((chat) => {
        const { repo, ...rest } = chat;
        if (!repo) return chat;
        let project = projects.find((p) => p.prefix === repo.prefix);
        if (!project) {
            // The message that started the scan is what can start it again.
            const targets = chat.messages.map((m) => (m.role === 'user' ? scanTarget(m.content) : null));
            const target = targets.filter((t) => t !== null).pop() ?? `https://github.com/${repo.prefix}`;
            project = { ...newProject(target), prefix: repo.prefix };
            projects.push(project);
        }
        return { ...rest, projectId: project.id } as unknown as T;
    });
    return { chats: moved, projects };
}
