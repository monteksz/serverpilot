"use client";

import { ChevronRight, Search, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import * as React from "react";

import { Input } from "@/components/ui/input";
import { DOC_CATEGORIES, docPath, searchDocs, type SearchHit } from "@/lib/docs";
import { cn } from "@/lib/utils";

export function DocsNav({
  onNavigate,
  idPrefix = "desktop",
}: {
  onNavigate?: () => void;
  /** Distinguishes the desktop and mobile instances for assistive tech and tests. */
  idPrefix?: string;
}) {
  const pathname = usePathname();
  const activeSlug = pathname.startsWith("/docs/") ? pathname.replace("/docs/", "") : "";
  const [query, setQuery] = React.useState("");
  const hits: SearchHit[] = React.useMemo(() => searchDocs(query), [query]);
  const searching = query.trim().length >= 2;

  return (
    <div className="flex h-full flex-col gap-3">
      <div className="relative">
        <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted" />
        <Input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search documentation"
          aria-label={idPrefix === "mobile" ? "Search documentation (mobile)" : "Search documentation"}
          className="pl-8 pr-8"
        />
        {query ? (
          <button
            type="button"
            onClick={() => setQuery("")}
            aria-label="Clear search"
            className="absolute right-2 top-2.5 text-muted hover:text-fg"
          >
            <X className="h-4 w-4" />
          </button>
        ) : null}
      </div>

      {searching ? (
        <div className="min-h-0 flex-1 overflow-y-auto">
          {hits.length === 0 ? (
            <div className="rounded-xl border border-dashed border-border/70 px-3 py-6 text-center">
              <p className="text-xs font-medium text-fg">No articles match “{query.trim()}”</p>
              <p className="mt-1 text-[11px] text-muted">
                Try a shorter word, or browse the categories on the left.
              </p>
            </div>
          ) : (
            <ul className="space-y-1">
              {hits.map((hit) => (
                <li key={hit.entry.article.slug}>
                  <Link
                    href={docPath(hit.entry.article.slug)}
                    onClick={onNavigate}
                    className="block rounded-lg px-2.5 py-2 transition-colors hover:bg-surface-2/60"
                  >
                    <p className="text-xs font-medium text-fg">{hit.entry.article.title}</p>
                    <p className="text-[10px] uppercase tracking-wide text-muted">
                      {hit.entry.category.title}
                    </p>
                    {hit.snippet ? (
                      <p className="mt-1 line-clamp-2 text-[11px] text-muted">{hit.snippet}…</p>
                    ) : null}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : (
        <nav className="min-h-0 flex-1 space-y-4 overflow-y-auto pr-1" aria-label="Documentation">
          <Link
            href="/docs"
            onClick={onNavigate}
            className={cn(
              "flex items-center justify-between rounded-lg px-2.5 py-1.5 text-xs font-medium",
              pathname === "/docs" ? "bg-accent/12 text-fg ring-1 ring-accent/25" : "text-muted hover:bg-surface-2/60 hover:text-fg",
            )}
          >
            Documentation home
            <ChevronRight className="h-3.5 w-3.5" />
          </Link>
          {DOC_CATEGORIES.map((category) => (
            <div key={category.id}>
              <p className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-widest text-muted">
                {category.title}
              </p>
              <ul className="space-y-0.5">
                {category.articles.map((article) => {
                  const active = activeSlug === article.slug;
                  return (
                    <li key={article.slug}>
                      <Link
                        href={docPath(article.slug)}
                        onClick={onNavigate}
                        aria-current={active ? "page" : undefined}
                        className={cn(
                          "block rounded-lg px-2.5 py-1.5 text-xs transition-colors",
                          active
                            ? "bg-accent/12 text-fg ring-1 ring-accent/25"
                            : "text-muted hover:bg-surface-2/60 hover:text-fg",
                        )}
                      >
                        {article.title}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </nav>
      )}
    </div>
  );
}
