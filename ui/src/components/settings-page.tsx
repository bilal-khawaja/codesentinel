import type { ReactNode } from 'react';

export function SettingsPage({ title, description, children }: { title: string; description: string; children: ReactNode }) {
    return (
        <div className="mx-auto w-full max-w-2xl space-y-4 p-6 py-8">
            <div className="space-y-1">
                <h1 className="text-xl font-bold">{title}</h1>
                <p className="text-sm text-muted-foreground">{description}</p>
            </div>
            {children}
        </div>
    );
}
