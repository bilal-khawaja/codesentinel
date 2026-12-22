import { Input } from '@heroui/react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { createFileRoute } from '@tanstack/react-router';
import { useState, type FormEvent } from 'react';
import { Moon, Sun } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Separator } from '@/components/ui/separator';
import { SettingsPage } from '@/components/settings-page';
import { ScrollArea } from '@/components/ui/scroll-area';
import { api, errorText } from '@/lib/tipc-client';
import { useThemeSetting } from '@/lib/use-theme-setting';
import type { Settings } from '@/types/api';

export const Route = createFileRoute('/settings')({ component: SettingsRoute });

function SettingsRoute() {
    const settings = useQuery({ queryKey: ['settings'], queryFn: () => api.getSettings() });
    return (
        <ScrollArea type="auto" className="h-full">
            <SettingsPage title="Settings" description="Appearance and access to the API.">
                <ThemeOption />
                <Separator />
                {settings.data && <SettingsForm current={settings.data} />}
            </SettingsPage>
        </ScrollArea>
    );
}

const THEMES = [
    { value: 'light', label: 'Light', icon: Sun },
    { value: 'dark', label: 'Dark', icon: Moon },
] as const;

function ThemeOption() {
    const [theme, setTheme] = useThemeSetting();

    return (
        <div className="flex items-center justify-between gap-4">
            <div className="space-y-0.5">
                <Label>Theme</Label>
                <p className="text-xs text-muted-foreground">Light or dark.</p>
            </div>
            <div className="flex gap-2">
                {THEMES.map(({ value, label, icon: Icon }) => (
                    <Button
                        key={value}
                        type="button"
                        variant={theme === value ? 'default' : 'outline'}
                        aria-pressed={theme === value}
                        onClick={() => setTheme(value)}
                    >
                        <Icon /> {label}
                    </Button>
                ))}
            </div>
        </div>
    );
}

function SettingsForm({ current }: { current: Settings }) {
    const queryClient = useQueryClient();
    const [key, setKey] = useState('');
    const save = useMutation({
        mutationFn: () => api.saveSettings({ key: key.trim() }),
        onSuccess: () => {
            setKey('');
            return queryClient.invalidateQueries();
        },
    });

    const submit = (event: FormEvent) => {
        event.preventDefault();
        save.mutate();
    };

    return (
        <form className="flex flex-col gap-3" onSubmit={submit}>
            <Label htmlFor="key">API key</Label>
            <Input
                id="key"
                className="w-full"
                type="password"
                autoComplete="off"
                placeholder={current.hasKey ? 'Saved. Type to replace' : 'API_KEY from pipeline/.env'}
                value={key}
                onChange={(event) => setKey(event.target.value)}
            />
            <Button type="submit">Save</Button>
            {save.isSuccess && <p className="text-sm text-muted-foreground">Saved.</p>}
            {save.error && <p className="text-sm text-destructive">{errorText(save.error)}</p>}
        </form>
    );
}
