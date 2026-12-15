# CodeSentinel UI

Desktop app for the CodeSentinel API. Paste a GitHub URL or pick a folder to scan it, read the findings in the reply, then ask about the code.
Electron, Vite, React, TypeScript, Tailwind, shadcn/ui, TanStack Router and Query, tipc.

```bash
cd ../graphRAG-pipeline-neo4j
just run    # once: Python and npm dependencies, Neo4j
just dev    # Neo4j, API and desktop app; the API needs API_KEY in pipeline/.env
```

`just serve` and `just ui` start them separately.

Enter the same `API_KEY` under Settings. It is stored encrypted and stays in the main process.
To scan local folders, list them in the API's `SCAN_ALLOWED_ROOTS`.

`just ui-typecheck`, `just test-ui` (needs bun), `just ui-package`, `just ui-make`.

## Using it

- **Projects**: one per repository or folder. Click one to start a chat about it; its earlier chats are listed under the input. The `+` on the heading adds a project.
- **Overview**: hover it and pick a project to see its page: last scan, open findings by severity, notes, sessions, **Scan again** and **Delete**.
- **Chats**: questions that belong to no project.

The window has no native frame. The app draws its own minimize, maximize and close buttons, and the sidebar title and top strip move the window. Changes to `src/main.ts` need a restart of the app.

Projects and chats are stored in the app only, so reinstalling loses them.

## Server address

The address is built into the app and not shown in it. Development uses the local API from `just serve`.
For a production build, put `VITE_API_URL=https://your-server` in `ui/.env.production`, then run `just ui-make`.
The address can still be read from the built app, so the server must rely on authentication, not on the address being secret.

