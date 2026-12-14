import { ArrowLeft, ArrowRight, ChevronRight } from "lucide-react";
import Link from "next/link";
import { notFound } from "next/navigation";

import { DocBody } from "@/components/docs/doc-blocks";
import { allDocSlugs, buildToc, docPath, getEntry, getNeighbours } from "@/lib/docs";

export function generateStaticParams() {
  return allDocSlugs().map((slug) => ({ slug: slug.split("/") }));
}

export function generateMetadata({ params }: { params: { slug: string[] } }) {
  const entry = getEntry(params.slug.join("/"));
  if (!entry) return { title: "ServerPilot — Documentation" };
  return { title: `${entry.article.title} — ServerPilot docs`, description: entry.article.summary };
}

export default function DocArticlePage({ params }: { params: { slug: string[] } }) {
  const slug = params.slug.join("/");
  const entry = getEntry(slug);
  if (!entry) notFound();

  const { article, category } = entry;
  const toc = buildToc(article.blocks);
  const ids = toc.map((item) => item.id);
  const { prev, next } = getNeighbours(slug);

  return (
    <div className="flex gap-6">
      <article className="min-w-0 flex-1">
        <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1 text-[11px] text-muted">
          <Link href="/docs" className="hover:text-fg">
            Docs
          </Link>
          <ChevronRight className="h-3 w-3" />
          <span>{category.title}</span>
          <ChevronRight className="h-3 w-3" />
          <span className="text-fg">{article.title}</span>
        </nav>

        <h1 className="mt-2 text-xl font-semibold text-fg">{article.title}</h1>
        <p className="mt-1 max-w-2xl text-xs text-muted">{article.summary}</p>

        <div className="mt-4 border-t border-border/60 pt-4">
          <DocBody blocks={article.blocks} ids={ids} />
        </div>

        <nav className="mt-6 grid gap-2 border-t border-border/60 pt-4 sm:grid-cols-2">
          {prev ? (
            <Link href={docPath(prev.article.slug)} className="rounded-xl border border-border px-3 py-2 transition-colors hover:bg-surface-2/50">
              <span className="flex items-center gap-1 text-[10px] uppercase tracking-widest text-muted">
                <ArrowLeft className="h-3 w-3" /> Previous
              </span>
              <span className="mt-0.5 block truncate text-xs font-medium text-fg">{prev.article.title}</span>
            </Link>
          ) : (
            <span />
          )}
          {next ? (
            <Link href={docPath(next.article.slug)} className="rounded-xl border border-border px-3 py-2 text-right transition-colors hover:bg-surface-2/50 sm:col-start-2">
              <span className="flex items-center justify-end gap-1 text-[10px] uppercase tracking-widest text-muted">
                Next <ArrowRight className="h-3 w-3" />
              </span>
              <span className="mt-0.5 block truncate text-xs font-medium text-fg">{next.article.title}</span>
            </Link>
          ) : null}
        </nav>
      </article>

      {toc.length > 1 ? (
        <aside className="hidden w-52 shrink-0 xl:block">
          <div className="sticky top-5">
            <p className="pb-1 text-[10px] font-semibold uppercase tracking-widest text-muted">On this page</p>
            <ul className="space-y-1 border-l border-border pl-2">
              {toc.map((item) => (
                <li key={item.id} className={item.level === 3 ? "pl-2" : undefined}>
                  <a href={`#${item.id}`} className="block text-[11px] text-muted hover:text-fg">
                    {item.text}
                  </a>
                </li>
              ))}
            </ul>
            <p className="mt-4 text-[10px] text-muted">
              Something wrong? The source lives in <code className="rounded bg-surface-2 px-1 py-0.5">web/lib/docs/</code>.
            </p>
          </div>
        </aside>
      ) : null}
    </div>
  );
}
