import { Minus, Square, X } from 'lucide-react';
import { api } from '@/lib/tipc-client';
import { cn } from '@/lib/utils';
import type { WindowAction } from '@/types/api';

const CONTROLS: { action: WindowAction; label: string; icon: typeof X; hover: string }[] = [
    { action: 'minimize', label: 'Minimize', icon: Minus, hover: 'hover:bg-muted hover:text-foreground' },
    { action: 'maximize', label: 'Maximize or restore', icon: Square, hover: 'hover:bg-muted hover:text-foreground' },
    { action: 'close', label: 'Close', icon: X, hover: 'hover:bg-destructive hover:text-white' },
];

/** The app's own window buttons: the window has no native frame. */
export function WindowControls() {
    return (
        <div className="flex gap-1 pr-2 [-webkit-app-region:no-drag]">
            {CONTROLS.map(({ action, label, icon: Icon, hover }) => (
                <button
                    key={action}
                    type="button"
                    aria-label={label}
                    title={label}
                    className={cn('flex size-7 items-center justify-center rounded-full text-muted-foreground transition-colors', hover)}
                    onClick={() => void api.controlWindow({ action })}
                >
                    <Icon className={action === 'maximize' ? 'size-3' : 'size-4'} />
                </button>
            ))}
        </div>
    );
}
