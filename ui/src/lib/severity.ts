import type { Severity } from '../types/api';

export const SEVERITIES: Severity[] = ['critical', 'high', 'medium', 'low', 'info'];

export const SEVERITY_CLASS: Record<Severity, string> = {
    critical: 'border-transparent bg-red-600 text-white',
    high: 'border-transparent bg-red-600 text-white',
    medium: 'border-transparent bg-orange-500 text-white',
    low: 'border-transparent bg-yellow-400 text-black',
    info: 'border-transparent bg-yellow-400 text-black',
};
