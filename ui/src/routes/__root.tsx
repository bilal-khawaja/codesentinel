import { createRootRoute, Outlet } from '@tanstack/react-router';
import type { CSSProperties } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AppSidebar } from '@/layout/sidebar';
import { WindowControls } from '@/layout/window-controls';
import { SidebarInset, SidebarProvider, SidebarTrigger } from '@/components/ui/sidebar';

const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });

export const Route = createRootRoute({ component: RootLayout });

function RootLayout() {
    return (
        <QueryClientProvider client={queryClient}>
            <SidebarProvider
                className="h-screen bg-background text-foreground"
                style={{ '--sidebar-width': '13rem' } as CSSProperties}
            >
                <AppSidebar />
                <SidebarInset className="h-screen min-w-0 overflow-hidden">
                    {/* Moves the window, in place of the title bar. The trigger opts itself out. */}
                    <div className="flex shrink-0 items-center justify-between border-b px-2 py-1 [-webkit-app-region:drag]">
                        <SidebarTrigger className="-ml-1 size-9" />
                        <WindowControls />
                    </div>
                    <div className="min-h-0 flex-1">
                        <Outlet />
                    </div>
                </SidebarInset>
            </SidebarProvider>
        </QueryClientProvider>
    );
}
