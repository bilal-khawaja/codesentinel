import { Link, useLocation, useNavigate } from '@tanstack/react-router';
import { ChevronRight, FolderGit2, LayoutDashboard, MessageSquare, Plus, Settings, X } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import wordmark from '@/assets/codesentinel-wordmark.png';
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible';
import {
    Sidebar,
    SidebarContent,
    SidebarHeader,
    SidebarMenu,
    SidebarMenuAction,
    SidebarMenuButton,
    SidebarMenuItem,
    SidebarMenuSub,
    SidebarMenuSubButton,
    SidebarMenuSubItem,
} from '@/components/ui/sidebar';
import { useChatStore, type Chat } from '@/lib/chat-store';
import { displayName } from '@/lib/projects';

const NAV_CLASS =
    'h-7 rounded-lg text-[10px] font-semibold tracking-wide text-sidebar-foreground/70 hover:bg-sidebar-accent/60 hover:text-sidebar-accent-foreground data-[active=true]:bg-sidebar-accent data-[active=true]:font-semibold data-[active=true]:text-sidebar-accent-foreground';
const HEADING_CLASS = 'flex h-6 cursor-default select-none items-center gap-2 px-2 text-[10px] font-semibold tracking-wide text-sidebar-foreground/70';
const LIST_CLASS = 'ml-3 w-auto gap-0 border-l border-sidebar-border pl-2';

/** A list item whose content drops down on hover, not click. Keyboard focus opens it too. The caller closes it on mouse leave. */
function HoverDropdown({
    item: Item,
    open,
    setOpen,
    className,
    children,
}: {
    item: typeof SidebarMenuItem;
    open: boolean;
    setOpen: (open: boolean) => void;
    className: string;
    children: ReactNode;
}) {
    return (
        <Collapsible asChild open={open}>
            <Item
                className={className}
                onMouseEnter={() => setOpen(true)}
                // Not focus from a click: it would hold the list open after the mouse left.
                onFocus={(event) => event.target.matches(':focus-visible') && setOpen(true)}
                onBlur={(event) => !event.currentTarget.contains(event.relatedTarget) && setOpen(false)}
            >
                {children}
            </Item>
        </Collapsible>
    );
}

export function AppSidebar() {
    const [overviewOpen, setOverviewOpen] = useState(false);
    const { pathname } = useLocation();
    const navigate = useNavigate();
    const projects = useChatStore((s) => s.projects);
    const chats = useChatStore((s) => s.chats);
    const activeId = useChatStore((s) => s.activeId);
    const select = useChatStore((s) => s.select);
    const remove = useChatStore((s) => s.remove);
    const newChat = useChatStore((s) => s.newChat);

    const open = (id: string | null) => {
        select(id);
        void navigate({ to: '/' });
    };
    // An unused empty chat is reused, so clicking around does not pile them up.
    const openProject = (projectId: string) => {
        const empty = chats.find((c) => c.projectId === projectId && !c.messages.length);
        if (empty) select(empty.id);
        else newChat(projectId);
        void navigate({ to: '/' });
    };
    const isOpen = (chat: Chat) => pathname === '/' && chat.id === activeId;

    return (
        <Sidebar className="[&_[data-sidebar=sidebar]]:bg-sidebar">
            <SidebarHeader className="px-4 py-4 [-webkit-app-region:drag]">
                {/* Used as a mask, so the one image is black in light mode and white in dark mode. */}
                <div
                    role="img"
                    aria-label="CodeSentinel"
                    className="aspect-[742/62] w-28 bg-sidebar-foreground/70 [mask-size:contain] [mask-repeat:no-repeat]"
                    style={{ maskImage: `url("${wordmark}")` }}
                />
            </SidebarHeader>
            <SidebarContent
                className="no-scrollbar gap-0 p-2"
                // Not on leaving Overview itself: closing then would move the projects from under the mouse.
                onMouseLeave={() => setOverviewOpen(false)}
            >
                <SidebarMenu className="gap-0.5">
                    <HoverDropdown item={SidebarMenuItem} open={overviewOpen} setOpen={setOverviewOpen} className="group/overview">
                        <SidebarMenuButton className={NAV_CLASS}>
                            <LayoutDashboard />
                            <span>Overview</span>
                            <ChevronRight className="ml-auto transition-transform duration-300 group-data-[state=open]/overview:rotate-90" />
                        </SidebarMenuButton>
                        <CollapsibleContent className="overflow-hidden duration-300 ease-in-out data-[state=closed]:animate-collapsible-up data-[state=open]:animate-collapsible-down motion-reduce:animate-none">
                            {/* Same left edge as the lists under Projects and Chats. */}
                            <SidebarMenuSub className={`${LIST_CLASS} mr-0 translate-x-0 gap-0 py-0 pr-0`}>
                                {projects.map((project) => (
                                    <SidebarMenuSubItem key={project.id}>
                                        <SidebarMenuSubButton asChild isActive={pathname === `/projects/${project.id}`} className={NAV_CLASS}>
                                            <Link to="/projects/$projectId" params={{ projectId: project.id }}>
                                                <span>{displayName(project, projects)}</span>
                                            </Link>
                                        </SidebarMenuSubButton>
                                    </SidebarMenuSubItem>
                                ))}
                            </SidebarMenuSub>
                        </CollapsibleContent>
                    </HoverDropdown>

                    <SidebarMenuItem>
                        <div className={HEADING_CLASS}>
                            <FolderGit2 className="size-4 shrink-0" />
                            Projects
                        </div>
                        <SidebarMenuAction asChild title="New project" className="top-0.5">
                            <Link to="/projects/new">
                                <Plus />
                                <span className="sr-only">New project</span>
                            </Link>
                        </SidebarMenuAction>
                        <SidebarMenu className={LIST_CLASS}>
                            {projects.map((project) => (
                                <SidebarMenuItem key={project.id}>
                                    <SidebarMenuButton
                                        className={NAV_CLASS}
                                        isActive={pathname === '/' && chats.some((c) => c.id === activeId && c.projectId === project.id)}
                                        onClick={() => openProject(project.id)}
                                    >
                                        <span>{displayName(project, projects)}</span>
                                    </SidebarMenuButton>
                                </SidebarMenuItem>
                            ))}
                        </SidebarMenu>
                    </SidebarMenuItem>

                    <SidebarMenuItem>
                        <div className={HEADING_CLASS}>
                            <MessageSquare className="size-4 shrink-0" />
                            Chats
                        </div>
                        <SidebarMenuAction className="top-0.5" aria-label="New chat" title="New chat" onClick={() => open(null)}>
                            <Plus />
                        </SidebarMenuAction>
                        <ul className={`${LIST_CLASS} `}>
                            {chats
                                .filter((c) => !c.projectId)
                                .map((chat) => (
                                    <li key={chat.id} className="group/menu-item relative">
                                        <SidebarMenuButton className={NAV_CLASS} isActive={isOpen(chat)} onClick={() => open(chat.id)}>
                                            <span>{chat.title}</span>
                                        </SidebarMenuButton>
                                        <SidebarMenuAction showOnHover aria-label={`Delete ${chat.title}`} onClick={() => remove(chat.id)}>
                                            <X />
                                        </SidebarMenuAction>
                                    </li>
                                ))}
                        </ul>
                    </SidebarMenuItem>

                    <SidebarMenuItem>
                        <SidebarMenuButton asChild isActive={pathname === '/settings'} className={NAV_CLASS}>
                            <Link to="/settings">
                                <Settings />
                                <span>Settings</span>
                            </Link>
                        </SidebarMenuButton>
                    </SidebarMenuItem>
                </SidebarMenu>
            </SidebarContent>
        </Sidebar>
    );
}
