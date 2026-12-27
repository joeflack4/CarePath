// Addresses, names and what may become a link.
import type { Source, Step } from './types';

export const askHref = '#guidelines';
export const searchHref = '#guidelines/search';
export const documentsHref = '#guidelines/documents';
export const connectHref = '#guidelines/connect';
export const documentHref = (id: string) => `${documentsHref}/${encodeURIComponent(id)}`;

export const sourceName = (source: Source) => (source === 'CMS' ? 'Medicare' : source);

export const STEPS: Record<Step['node'], string> = {
  decide: 'Decide what to look up',
  look_up: 'Look it up',
  write: 'Write the answer',
  check: 'Check the answer',
};

/** A document's version in words. Some already say what they are, such as "Version 5" or "Reviewed May 14, 2024" */
export const versionWords = (version: string) => (/^(version|reviewed|updated)\b/i.test(version) ? version : `Version ${version}`);

/** The sites the documents come from. A passage's link goes nowhere else */
const HOSTS = ['cms.gov', 'cdc.gov', 'ahrq.gov'];

/** The address, if it may be a link: http or https, on one of those sites */
export function safeUrl(url: string): string | null {
  try {
    const parsed = new URL(url);
    const host = parsed.hostname;
    const known = HOSTS.some((h) => host === h || host.endsWith(`.${h}`));
    return known && (parsed.protocol === 'https:' || parsed.protocol === 'http:') ? parsed.href : null;
  } catch {
    return null;
  }
}

/** A sentence without the "[1]" marks, which the page shows as buttons instead */
export const unmarked = (text: string) => text.replace(/\s*\[\d+(?:\s*,\s*\d+)*\]/g, '').trim();
