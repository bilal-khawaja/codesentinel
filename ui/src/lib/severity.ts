import type { Severity } from '../types/api';

export const SEVERITIES: Severity[] = ['critical', 'high', 'medium', 'low', 'info'];

export const SEVERITY_CLASS: Record<Severity, string> = {
    critical: 'rounded-full px-2.5 text-[11px] font-normal bg-danger-soft text-danger-soft-foreground',
    high: 'rounded-full px-2.5 text-[11px] font-normal bg-danger-soft text-danger-soft-foreground',
    medium: 'rounded-full px-2.5 text-[11px] font-normal bg-orange-500/15 text-orange-600 dark:text-orange-400',
    low: 'rounded-full px-2.5 text-[11px] font-normal bg-yellow-400/20 text-yellow-700 dark:text-yellow-300',
    info: 'rounded-full px-2.5 text-[11px] font-normal bg-default-soft text-default-soft-foreground',
};
