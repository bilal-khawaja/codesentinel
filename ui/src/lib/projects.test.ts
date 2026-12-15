import { describe, expect, test } from 'bun:test';
import { toProjects } from './chat-migration';
import { displayName, newProject, projectKey, projectName } from './projects';

describe('projects', () => {
    test('one key for every way of writing a source', () => {
        expect(projectKey('https://github.com/Owner/Repo.git')).toBe('owner/repo');
        expect(projectKey('github.com/owner/repo/tree/main/src')).toBe('owner/repo');
        expect(projectKey('C:\\Code\\App\\')).toBe(projectKey('c:/code/app'));
    });

    test('named after the repository, with the owner only when names clash', () => {
        expect(projectName('https://github.com/owner/cognitiv')).toBe('cognitiv');
        expect(projectName('C:\\Code\\shop.zip')).toBe('shop');
        const mine = newProject('github.com/me/app');
        const theirs = newProject('github.com/them/app');
        expect(displayName(mine, [mine])).toBe('app');
        expect(displayName(mine, [mine, theirs])).toBe('me/app');
    });

    test('old chats about the same repository share a project', () => {
        const chat = (id: string) => ({
            id,
            messages: [{ role: 'user', content: 'https://github.com/o/r' }],
            repo: { source: 'o/r', prefix: 'o/r' },
        });
        const { chats, projects } = toProjects([chat('1'), chat('2'), { id: '3', messages: [] }]);
        expect(projects.map((p) => [p.name, p.prefix, p.target])).toEqual([['r', 'o/r', 'https://github.com/o/r']]);
        expect(chats.map((c) => (c as { projectId?: string }).projectId)).toEqual([projects[0].id, projects[0].id, undefined]);
    });
});
