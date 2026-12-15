import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';
import { ChevronRight } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Spinner } from '@/components/ui/spinner';
import { SEVERITY_CLASS } from '@/lib/severity';
import { api, errorText } from '@/lib/tipc-client';
import { cn } from '@/lib/utils';
import type { Finding, FindingDetail } from '@/types/api';

const PAGE_SIZE = 10;
const MAX_SHOWN = 200;

/** A scanned repository's open findings, inside a chat reply. Finding text is untrusted: text only. */
export function FindingsBlock({ source, jobId }: { source: string; jobId: string }) {
    const [limit, setLimit] = useState(PAGE_SIZE);
    const [openId, setOpenId] = useState<string | null>(null);
    const page = useQuery({
        queryKey: ['findings', jobId, limit],
        queryFn: () => api.findings({ source, status: 'open', limit }),
        placeholderData: keepPreviousData,
    });

    if (page.error) return <p className="text-sm text-destructive">{errorText(page.error)}</p>;
    if (!page.data) return <Spinner className="size-4 text-muted-foreground" />;
    const { items, total } = page.data;
    if (total === 0) return null;

    return (
        <section aria-label="Open findings" className="flex flex-col gap-2">
            <h2 className="text-center text-sm font-semibold">
                {total} open {total === 1 ? 'finding' : 'findings'}
            </h2>
            {items.map((finding) => (
                <FindingCard
                    key={finding.id}
                    finding={finding}
                    source={source}
                    open={openId === finding.id}
                    onToggle={() => setOpenId(openId === finding.id ? null : finding.id)}
                />
            ))}
            {items.length < Math.min(total, MAX_SHOWN) && (
                <Button variant="ghost" size="sm" className="self-center" onClick={() => setLimit((n) => Math.min(n + PAGE_SIZE, MAX_SHOWN))}>
                    Show more ({items.length} of {total})
                </Button>
            )}
        </section>
    );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
    return (
        <section className="flex flex-col gap-1">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{title}</h3>
            {children}
        </section>
    );
}

function FindingCard({ finding, source, open, onToggle }: { finding: Finding; source: string; open: boolean; onToggle: () => void }) {
    const detail = useQuery({ queryKey: ['finding', finding.id], queryFn: () => api.finding({ id: finding.id }), enabled: open });

    return (
        <div className="overflow-hidden rounded-xl border bg-card">
            <button
                type="button"
                aria-expanded={open}
                className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-muted/50"
                onClick={onToggle}
            >
                <Badge className={cn('w-20 shrink-0 justify-center capitalize', SEVERITY_CLASS[finding.severity])}>
                    {finding.severity}
                </Badge>
                <span className="min-w-0 flex-1">
                    <span className="block font-semibold">{finding.title}</span>
                    {/* Every finding here is in this repository, so its prefix is left out. */}
                    <span className="mt-0.5 block break-all font-mono text-xs text-muted-foreground">
                        {finding.file.replace(`${source}/`, '')}:{finding.start_line}
                    </span>
                </span>
                {/* Loading shows here, so the card only grows once there is something to read. */}
                {open && detail.isLoading ? (
                    <Spinner className="size-4 shrink-0" />
                ) : (
                    <ChevronRight className={cn('size-4 shrink-0 transition-transform', open && 'rotate-90')} />
                )}
            </button>
            {open && detail.error && <p className="border-t px-4 py-3 text-destructive">{errorText(detail.error)}</p>}
            {open && detail.data && <FindingDetails data={detail.data} />}
        </div>
    );
}

function FindingDetails({ data }: { data: FindingDetail }) {
    return (
        <div className="flex flex-col gap-4 border-t px-4 py-3 leading-relaxed">
            <div className="flex flex-wrap gap-2">
                <Badge variant="outline">{data.category}</Badge>
                {data.cwe && <Badge variant="outline">{data.cwe}</Badge>}
                <Badge variant="outline">{data.confidence} confidence</Badge>
                <Badge variant="outline">found by {data.detector}</Badge>
            </div>
            {data.explanation && <Section title="What"><p>{data.explanation}</p></Section>}
            {data.scenario && <Section title="How it goes wrong"><p>{data.scenario}</p></Section>}
            <Section title="Fix"><p>{data.fix}</p></Section>
            {data.code && (
                <Section title="Code">
                    <ScrollArea horizontal type="auto" className="rounded-md bg-muted" viewportClassName="max-h-96">
                        <pre className="p-3 text-xs">{data.code}</pre>
                    </ScrollArea>
                </Section>
            )}
        </div>
    );
}
