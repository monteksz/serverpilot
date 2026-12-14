import { describe, expect, it } from "vitest";

import {
  DOC_ARTICLE_COUNT,
  DOC_CATEGORIES,
  DOC_ENTRIES,
  allDocSlugs,
  buildToc,
  docPath,
  getEntry,
  getNeighbours,
  searchDocs,
  slugifyHeading,
} from "@/lib/docs";

function allText(strings: string[]): string {
  return strings.join(" ");
}

describe("documentation registry", () => {
  it("exposes every requested category", () => {
    const ids = DOC_CATEGORIES.map((category) => category.id);
    expect(ids).toEqual([
      "getting-started",
      "installation",
      "quickstart",
      "connection",
      "monitoring",
      "management",
      "security",
      "troubleshooting",
      "faq",
      "changelog",
    ]);
    expect(DOC_ARTICLE_COUNT).toBeGreaterThanOrEqual(30);
  });

  it("has unique slugs that follow the category prefix", () => {
    const slugs = allDocSlugs();
    expect(new Set(slugs).size).toBe(slugs.length);
    for (const category of DOC_CATEGORIES) {
      for (const article of category.articles) {
        expect(article.slug.startsWith(`${category.id}/`)).toBe(true);
        expect(article.title.length).toBeGreaterThan(0);
        expect(article.summary.length).toBeGreaterThan(10);
        expect(article.blocks.length).toBeGreaterThan(0);
      }
    }
  });

  it("resolves an article by slug and returns neighbouring entries", () => {
    const entry = getEntry("security/rbac");
    expect(entry?.article.title).toBe("RBAC permissions");
    const middle = DOC_ENTRIES[5];
    const { prev, next } = getNeighbours(middle.article.slug);
    expect(prev?.index).toBe(middle.index - 1);
    expect(next?.index).toBe(middle.index + 1);
    expect(getEntry("does/not/exist")).toBeUndefined();
    expect(getNeighbours(allDocSlugs()[0]).prev).toBeUndefined();
    expect(getNeighbours(allDocSlugs().at(-1)!).next).toBeUndefined();
  });

  it("builds a table of contents with unique anchors", () => {
    const article = getEntry("management/recovery-and-failures")!;
    const toc = buildToc(article.article.blocks);
    expect(toc.length).toBeGreaterThan(1);
    const ids = toc.map((item) => item.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids.every((id) => /^[a-z0-9-]+$/.test(id))).toBe(true);
    expect(slugifyHeading("FAQ & notes!")).toBe("faq-notes");
    expect(slugifyHeading("  Spaced  Out  ")).toBe("spaced-out");
  });
});

describe("documentation search", () => {
  it("returns nothing for a too-short query", () => {
    expect(searchDocs("")).toEqual([]);
    expect(searchDocs("a")).toEqual([]);
  });

  it("finds articles by title", () => {
    const hits = searchDocs("rbac");
    expect(hits[0].entry.article.slug).toBe("security/rbac");
  });

  it("finds articles by body content and returns a snippet", () => {
    const hits = searchDocs("noeviction");
    expect(hits.length).toBeGreaterThan(0);
    expect(hits.some((hit) => hit.snippet && hit.snippet.length > 0)).toBe(true);
  });

  it("ranks title matches above body-only matches", () => {
    const hits = searchDocs("ssh host-key verification");
    expect(hits.length).toBeGreaterThan(0);
    expect(hits[0].entry.article.slug).toBe("connection/ssh-host-key-verification");
  });

  it("returns an empty list for a term that does not exist", () => {
    expect(searchDocs("zzzznotthere")).toEqual([]);
  });
});

describe("documentation content accuracy", () => {
  it("only links to articles that exist", () => {
    const slugs = new Set(allDocSlugs());
    for (const entry of DOC_ENTRIES) {
      for (const block of entry.article.blocks) {
        const strings =
          block.kind === "ul" || block.kind === "ol"
            ? block.items
            : block.kind === "table"
              ? [...block.head, ...block.rows.flat()]
              : block.kind === "p" || block.kind === "h2" || block.kind === "h3" || block.kind === "note"
                ? [block.text]
                : [];
        const text = allText(strings);
        for (const match of text.matchAll(/\]\((\/docs\/[^)#]+)\)/g)) {
          const target = match[1].replace("/docs/", "");
          expect(slugs.has(target), `${entry.article.slug} links to missing ${target}`).toBe(true);
        }
      }
    }
  });

  it("keeps same-page anchors resolvable", () => {
    for (const entry of DOC_ENTRIES) {
      const ids = new Set(buildToc(entry.article.blocks).map((item) => item.id));
      for (const block of entry.article.blocks) {
        const strings =
          block.kind === "ul" || block.kind === "ol"
            ? block.items
            : block.kind === "p" || block.kind === "note"
              ? [block.text]
              : [];
        for (const match of allText(strings).matchAll(/\]\(#([a-z0-9-]+)\)/g)) {
          expect(ids.has(match[1]), `${entry.article.slug} has a dead anchor #${match[1]}`).toBe(true);
        }
      }
    }
  });

  it("never ships placeholder secrets", () => {
    const text = JSON.stringify(DOC_ENTRIES).toLowerCase();
    for (const banned of ["livepassword", "compose-test-pw", "begin openssh private key", "zk3vq9"]) {
      expect(text.includes(banned)).toBe(false);
    }
  });

  it("states the honest limitations explicitly", () => {
    const text = JSON.stringify(DOC_ENTRIES).toLowerCase();
    expect(text).toContain("untested");
    expect(text).toContain("no 2fa");
    expect(text).toContain("systemd");
  });

  it("builds every article path the same way", () => {
    expect(docPath("faq/general")).toBe("/docs/faq/general");
  });
});
