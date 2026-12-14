export type DocBlock =
  | { kind: "p"; text: string }
  | { kind: "h2"; text: string }
  | { kind: "h3"; text: string }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; items: string[] }
  | { kind: "code"; lang?: string; caption?: string; code: string }
  | { kind: "note"; tone?: "info" | "warn" | "danger"; title?: string; text: string }
  | { kind: "table"; head: string[]; rows: string[][] };

export interface DocArticle {
  /** Path segment(s) below /docs, e.g. "getting-started/what-is-serverpilot". */
  slug: string;
  title: string;
  /** One line shown in the sidebar tooltip, search results and the docs landing page. */
  summary: string;
  /** Extra words that should match in search (product names, synonyms). */
  keywords?: string[];
  blocks: DocBlock[];
}

export interface DocCategory {
  id: string;
  title: string;
  description: string;
  articles: DocArticle[];
}
