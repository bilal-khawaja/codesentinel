import { CircleAlertIcon, CodeIcon, DownloadIcon, NetworkIcon, SearchIcon, ShieldIcon, type LucideIcon } from 'lucide-react';
import {
    ChainOfThought,
    ChainOfThoughtContent,
    ChainOfThoughtHeader,
    ChainOfThoughtStep,
} from '@/components/ai-elements/chain-of-thought';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import { ScrollArea } from '@/components/ui/scroll-area';
import type { ChatStep, Job } from '@/types/api';

const TOOLS: Record<string, [title: string, icon: LucideIcon]> = {
    search_communities: ['Searched the graph overview', NetworkIcon],
    retrieve_data: ['Searched the code', SearchIcon],
    find_symbol: ['Read a symbol', CodeIcon],
    get_neighbors: ['Followed code links', NetworkIcon],
    security_summary: ['Summarised security findings', ShieldIcon],
    list_findings: ['Listed findings', ShieldIcon],
    get_finding: ['Opened a finding', ShieldIcon],
    search_findings: ['Searched findings', SearchIcon],
};

/** Shown until the answer arrives: the API sends the tool calls with it, not one by one. */
export function Researching() {
    return (
        <ChainOfThought defaultOpen>
            <ChainOfThoughtHeader>
                <span className="shimmer">Researching</span>
            </ChainOfThoughtHeader>
            <ChainOfThoughtContent>
                <ChainOfThoughtStep icon={SearchIcon} label="Looking through the code" status="active" />
            </ChainOfThoughtContent>
        </ChainOfThought>
    );
}

const STAGES: [stage: string, label: string, icon: LucideIcon][] = [
    ['fetching', 'Fetching the repository', DownloadIcon],
    ['ingest', 'Reading files', CodeIcon],
    ['indexing', 'Linking and indexing', NetworkIcon],
    ['review', 'Reviewing for issues', ShieldIcon],
    ['dependencies', 'Checking secrets and dependencies', ShieldIcon],
];

/** A scan's stages: live while it runs, all done afterwards. */
export function ScanSteps({ job }: { job: Job | null }) {
    const running = !job || job.status === 'queued' || job.status === 'running';
    const current = STAGES.findIndex(([stage]) => stage === job?.progress.stage);
    // Before the first report the scan is waiting or starting: that counts as the first stage.
    const reached = running ? STAGES.slice(0, Math.max(current, 0) + 1) : STAGES;

    return (
        // Keyed so that it opens while running and folds once the scan ends.
        <ChainOfThought key={String(running)} defaultOpen={running}>
            <ChainOfThoughtHeader>
                {running ? <span className="shimmer">Scanning</span> : 'Scan steps'}
            </ChainOfThoughtHeader>
            <ChainOfThoughtContent>
                {reached.map(([stage, label, icon], index) => {
                    const active = running && index === reached.length - 1;
                    const progress = active && job?.progress.stage === stage ? job.progress : null;
                    return (
                        <ChainOfThoughtStep
                            key={stage}
                            icon={icon}
                            label={label}
                            status={active ? 'active' : 'complete'}
                            description={progress && progress.total > 0 ? `${progress.done} of ${progress.total}` : undefined}
                        />
                    );
                })}
            </ChainOfThoughtContent>
        </ChainOfThought>
    );
}

/** The agent's tool calls. Input and output can quote scanned code: text only. */
export function AgentSteps({ steps }: { steps: ChatStep[] }) {
    const failed = steps.filter((step) => step.failed).length;

    return (
        <ChainOfThought>
            <ChainOfThoughtHeader>
                {steps.length ? `Researched in ${steps.length} ${steps.length === 1 ? 'step' : 'steps'}` : 'Answered without lookups'}
                {failed > 0 && `, ${failed} failed`}
            </ChainOfThoughtHeader>
            <ChainOfThoughtContent>
                {steps.map((step, index) => {
                    const [title, icon] = TOOLS[step.tool] ?? [step.tool, SearchIcon];
                    return (
                        <ChainOfThoughtStep
                            key={index}
                            icon={step.failed ? CircleAlertIcon : icon}
                            label={title}
                            description={step.input && <span className="[overflow-wrap:anywhere]">{step.input}</span>}
                            className={step.failed ? 'text-destructive' : undefined}
                        >
                            <Collapsible>
                                <CollapsibleTrigger className="text-xs underline underline-offset-2 hover:text-foreground">
                                    Result
                                </CollapsibleTrigger>
                                <CollapsibleContent>
                                    <ScrollArea type="auto" className="mt-2 rounded-md bg-muted" viewportClassName="max-h-64">
                                        <pre className="whitespace-pre-wrap p-3 text-xs [overflow-wrap:anywhere]">
                                            {step.output || 'No output'}
                                        </pre>
                                    </ScrollArea>
                                </CollapsibleContent>
                            </Collapsible>
                        </ChainOfThoughtStep>
                    );
                })}
            </ChainOfThoughtContent>
        </ChainOfThought>
    );
}
