import { changelog } from "./content/changelog";
import { connection } from "./content/connection";
import { faq } from "./content/faq";
import { gettingStarted } from "./content/getting-started";
import { installation } from "./content/installation";
import { management } from "./content/management";
import { monitoring } from "./content/monitoring";
import { quickstart } from "./content/quickstart";
import { security } from "./content/security";
import { troubleshooting } from "./content/troubleshooting";
import type { DocArticle, DocBlock, DocCategory } from "./types";

export type { DocArticle, DocBlock, DocCategory } from "./types";

export const DOC_CATEGORIES: DocCategory[] = [
  gettingStarted,
  installation,
  quickstart,
  connection,
  monitoring,
  management,
  security,
  troubleshooting,
  faq,
  changelog,
];

export interface DocEntry {
  article: DocArticle;
  category: DocCategory;
  /** Position in the global ordering, used for prev/next. */
  index: number;
}

const ENTRIES: DocEntry[] = DOC_CATEGORIES.flatMap((category) =>
  category.articles.map((article) => ({ article, category, index: 0 })),
).map((entry, index) => ({ ...entry, index }));

export const DOC_ENTRIES: DocEntry[] = ENTRIES;

export const DOC_ARTICLE_COUNT = ENTRIES.length;

export function getEntry(slug: string): DocEntry | undefined {
  return ENTRIES.find((entry) => entry.article.slug === slug);
}

export function getNeighbours(slug: string): { prev?: DocEntry; next?: DocEntry } {
  const current = getEntry(slug);
  if (!current) return {};
  return {
    prev: ENTRIES[current.index - 1],
    next: ENTRIES[current.index + 1],
  };
}

export function allDocSlugs(): string[] {
  return ENTRIES.map((entry) => entry.article.slug);
}

/** Stable, readable anchor for a heading; duplicates get a numeric suffix. */
export function slugifyHeading(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9\s-]/g, "")
    .trim()
    .replace(/\s+/g, "-");
}

export interface TocItem {
  id: string;
  text: string;
  level: 2 | 3;
}

export function buildToc(blocks: DocBlock[]): TocItem[] {
  const used = new Map<string, number>();
  const items: TocItem[] = [];
  for (const block of blocks) {
    if (block.kind !== "h2" && block.kind !== "h3") continue;
    const base = slugifyHeading(block.text) || "section";
    const seen = used.get(base) ?? 0;
    used.set(base, seen + 1);
    items.push({ id: seen === 0 ? base : `${base}-${seen + 1}`, text: block.text, level: block.kind === "h2" ? 2 : 3 });
  }
  return items;
}

/** Anchors rendered by the article view, in document order (same algorithm as buildToc). */
export function headingIds(blocks: DocBlock[]): string[] {
  return buildToc(blocks).map((item) => item.id);
}

export interface SearchHit {
  entry: DocEntry;
  /** Snippet of the block that matched, with the matched term left in place. */
  snippet?: string;
}

function plainText(block: DocBlock): string {
  switch (block.kind) {
    case "p":
    case "h2":
    case "h3":
      return block.text;
    case "ul":
    case "ol":
      return block.items.join(" ");
    case "code":
      return `${block.caption ?? ""} ${block.code}`;
    case "note":
      return `${block.title ?? ""} ${block.text}`;
    case "table":
      return [...block.head, ...block.rows.flat()].join(" ");
    default:
      return "";
  }
}

function stripMarkup(text: string): string {
  return text
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, "$1");
}

/**
 * Case-insensitive search over titles, summaries, keywords and article bodies.
 * Deliberately simple: no index, no fuzzy matching — a linear scan over a few dozen
 * articles is instant and has no dependency.
 */
export function searchDocs(rawQuery: string, limit = 12): SearchHit[] {
  const query = rawQuery.trim().toLowerCase();
  if (query.length < 2) return [];
  const terms = query.split(/\s+/).filter(Boolean);
  const hits: Array<SearchHit & { score: number }> = [];

  for (const entry of ENTRIES) {
    const { article, category } = entry;
    const title = article.title.toLowerCase();
    const summary = article.summary.toLowerCase();
    const keywords = (article.keywords ?? []).join(" ").toLowerCase();
    const bodyText = article.blocks.map(plainText).join(" ").toLowerCase();

    let score = 0;
    let snippet: string | undefined;

    for (const term of terms) {
      if (title.includes(term)) score += 8;
      if (keywords.includes(term)) score += 4;
      if (summary.includes(term)) score += 3;
      if (category.title.toLowerCase().includes(term)) score += 1;
      if (bodyText.includes(term)) {
        score += 2;
        if (!snippet) {
          const block = article.blocks.find((candidate) => plainText(candidate).toLowerCase().includes(term));
          if (block) snippet = stripMarkup(plainText(block)).slice(0, 160);
        }
      }
    }

    if (score > 0) hits.push({ entry, snippet, score });
  }

  return hits
    .sort((a, b) => b.score - a.score || a.entry.article.title.localeCompare(b.entry.article.title))
    .slice(0, limit)
    .map(({ entry, snippet }) => ({ entry, snippet }));
}

/** Public URL for an article. */
export function docPath(slug: string): string {
  return `/docs/${slug}`;
}
