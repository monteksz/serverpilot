import { ArrowRight, BookOpen } from "lucide-react";
import Link from "next/link";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { DOC_ARTICLE_COUNT, DOC_CATEGORIES, docPath } from "@/lib/docs";

export default function DocsHomePage() {
  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-lg font-semibold text-fg">Documentation</h1>
        <p className="mt-1 max-w-2xl text-sm text-muted">
          Everything needed to install, connect, monitor, manage and troubleshoot ServerPilot —
          {` ${DOC_ARTICLE_COUNT} articles in ${DOC_CATEGORIES.length} sections`}. Written against the code in this
          repository: anything not implemented is described as a limitation rather than as a feature.
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {DOC_CATEGORIES.map((category) => (
          <Card key={category.id}>
            <CardHeader className="items-start">
              <CardTitle className="flex items-center gap-2 text-sm">
                <BookOpen className="h-4 w-4 text-accent" />
                {category.title}
              </CardTitle>
              <span className="rounded-full bg-surface-2 px-2 py-0.5 text-[10px] text-muted">
                {category.articles.length}
              </span>
            </CardHeader>
            <CardContent className="space-y-2">
              <p className="text-xs text-muted">{category.description}</p>
              <ul className="space-y-0.5">
                {category.articles.map((article) => (
                  <li key={article.slug}>
                    <Link
                      href={docPath(article.slug)}
                      className="group flex items-center justify-between gap-2 rounded-md px-1 py-1 text-xs text-muted hover:text-fg"
                    >
                      <span className="truncate">{article.title}</span>
                      <ArrowRight className="h-3 w-3 shrink-0 opacity-0 transition-opacity group-hover:opacity-100" />
                    </Link>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        ))}
      </div>

      <Card>
        <CardContent className="space-y-1 pt-4 text-xs text-muted">
          <p className="font-medium text-fg">Honesty policy</p>
          <p>
            Platform limits are stated where they exist: no arbitrary shell execution, no 2FA, no
            password-reset email, per-process rate limiting, SSH service management only on hosts
            with systemd. Deployment scenarios that were never run are marked as untested in
            <span className="text-fg"> Supported operating systems</span>.
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
