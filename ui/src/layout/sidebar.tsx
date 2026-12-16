import { Link, useLocation, useNavigate } from '@tanstack/react-router';
import { ChevronRight, FolderGit2, LayoutDashboard, Plus, Settings, X } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import wordmark from '@/assets/codesentinel-wordmark.png';
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible';
import {
    Sidebar,
    SidebarContent,
    SidebarGroup,
    SidebarGroupAction,
    SidebarGroupContent,
    SidebarGroupLabel,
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

/** A list item whose content drops down on hover, not click. Keyboard focus opens it too. */
function HoverDropdown({ item: Item, className, children }: { item: typeof SidebarMenuItem; className: string; children: ReactNode }) {
    const [open, setOpen] = useState(false);
    return (
        <Collapsible asChild open={open}>
            <Item
                className={className}
                onMouseEnter={() => setOpen(true)}
                onMouseLeave={() => setOpen(false)}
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
        <Sidebar className="overflow-hidden rounded-r-2xl border-y">
            <SidebarHeader className="px-4 pt-4 pb-8 [-webkit-app-region:drag]">
                {/* Used as a mask, so the one image is black in light mode and white in dark mode. */}
                <div
                    role="img"
                    aria-label="CodeSentinel"
                    className="aspect-[742/62] w-28 min-[1000px]:w-36 bg-black [mask-size:contain] [mask-repeat:no-repeat] dark:bg-white"
                    style={{ maskImage: `url("${wordmark}")` }}
                />
            </SidebarHeader>
            <SidebarContent className="gap-0">
                <SidebarGroup className="py-0.5">
                    <SidebarGroupContent>
                        <SidebarMenu>
                            <HoverDropdown item={SidebarMenuItem} className="group/overview">
                                <SidebarMenuButton>
                                    <LayoutDashboard />
                                    <span>Overview</span>
                                    <ChevronRight className="ml-auto transition-transform duration-300 group-data-[state=open]/overview:rotate-90" />
                                </SidebarMenuButton>
                                <CollapsibleContent className="overflow-hidden duration-300 ease-in-out data-[state=closed]:animate-collapsible-up data-[state=open]:animate-collapsible-down motion-reduce:animate-none">
                                    <SidebarMenuSub className="mr-0 pr-0">
                                        {projects.map((project) => (
                                            <SidebarMenuSubItem key={project.id}>
                                                <SidebarMenuSubButton asChild isActive={pathname === `/projects/${project.id}`}>
                                                    <Link to="/projects/$projectId" params={{ projectId: project.id }}>
                                                        <FolderGit2 />
                                                        <span>{displayName(project, projects)}</span>
                                                    </Link>
                                                </SidebarMenuSubButton>
                                            </SidebarMenuSubItem>
                                        ))}
                                    </SidebarMenuSub>
                                </CollapsibleContent>
                            </HoverDropdown>
                        </SidebarMenu>
                    </SidebarGroupContent>
                </SidebarGroup>
                <SidebarGroup className="py-0.5">
                    {/* Its own hover area, so hovering a project below does not reveal this +. */}
                    <div className="group/label relative">
                        <SidebarGroupLabel className="text-sm text-sidebar-foreground/60">Projects</SidebarGroupLabel>
                        <SidebarGroupAction
                            asChild
                            title="New project"
                            className="top-1.5 right-1 opacity-0 transition-opacity duration-200 group-hover/label:opacity-100 focus-visible:opacity-100"
                        >
                            <Link to="/projects/new">
                                <Plus />
                                <span className="sr-only">New project</span>
                            </Link>
                        </SidebarGroupAction>
                    </div>
                    <SidebarGroupContent>
                        <SidebarMenu>
                            {projects.map((project) => (
                                <SidebarMenuItem key={project.id}>
                                    <SidebarMenuButton
                                        isActive={pathname === '/' && chats.some((c) => c.id === activeId && c.projectId === project.id)}
                                        onClick={() => openProject(project.id)}
                                    >
                                        <FolderGit2 />
                                        <span>{displayName(project, projects)}</span>
                                    </SidebarMenuButton>
                                </SidebarMenuItem>
                            ))}
                        </SidebarMenu>
                    </SidebarGroupContent>
                </SidebarGroup>
                <SidebarGroup className="py-0.5">
                    <SidebarGroupLabel className="text-sm text-sidebar-foreground/60">Chats</SidebarGroupLabel>
                    <SidebarGroupContent>
                        <SidebarMenu>
                            <SidebarMenuItem>
                                <SidebarMenuButton onClick={() => open(null)}>
                                    <Plus />
                                    <span>New chat</span>
                                </SidebarMenuButton>
                            </SidebarMenuItem>
                            {chats
                                .filter((c) => !c.projectId)
                                .map((chat) => (
                                    <SidebarMenuItem key={chat.id}>
                                        <SidebarMenuButton isActive={isOpen(chat)} onClick={() => open(chat.id)}>
                                            <span>{chat.title}</span>
                                        </SidebarMenuButton>
                                        <SidebarMenuAction showOnHover aria-label={`Delete ${chat.title}`} onClick={() => remove(chat.id)}>
                                            <X />
                                        </SidebarMenuAction>
                                    </SidebarMenuItem>
                                ))}
                        </SidebarMenu>
                    </SidebarGroupContent>
                </SidebarGroup>
                <SidebarGroup className="py-0.5">
                    <SidebarGroupContent>
                        <SidebarMenu>
                            <SidebarMenuItem>
                                <SidebarMenuButton asChild isActive={pathname === '/settings'}>
                                    <Link to="/settings">
                                        <Settings />
                                        <span>Settings</span>
                                    </Link>
                                </SidebarMenuButton>
                            </SidebarMenuItem>
                        </SidebarMenu>
                    </SidebarGroupContent>
                </SidebarGroup>
            </SidebarContent>
        </Sidebar>
    );
}
