import Link from "next/link";
import * as React from "react";

import type { DocBlock } from "@/lib/docs/types";
import { cn } from "@/lib/utils";

/** Renders `code`, **bold** and [links](target) inside a line of text. */
function Inline({ text }: { text: string }) {
  const tokens = text.split(/(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g).filter(Boolean);
  return (
    <>
      {tokens.map((token, index) => {
        if (token.startsWith("`") && token.endsWith("`")) {
          return (
            <code key={index} className="rounded bg-surface-2 px-1 py-0.5 font-mono text-[0.85em] text-fg">
              {token.slice(1, -1)}
            </code>
          );
        }
        if (token.startsWith("**") && token.endsWith("**")) {
          return (
            <strong key={index} className="font-semibold text-fg">
              {token.slice(2, -2)}
            </strong>
          );
        }
        const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(token);
        if (link) {
          const [, label, href] = link;
          if (href.startsWith("http")) {
            return (
              <a key={index} href={href} target="_blank" rel="noreferrer" className="text-accent underline decoration-accent/40 underline-offset-2 hover:decoration-accent">
                {label}
              </a>
            );
          }
          return (
            <Link key={index} href={href} className="text-accent underline decoration-accent/40 underline-offset-2 hover:decoration-accent">
              {label}
            </Link>
          );
        }
        return <React.Fragment key={index}>{token}</React.Fragment>;
      })}
    </>
  );
}

const NOTE_STYLES = {
  info: "border-accent/30 bg-accent/5",
  warn: "border-warn/30 bg-warn/5",
  danger: "border-danger/30 bg-danger/5",
} as const;

const NOTE_ICON = { info: "ℹ", warn: "⚠", danger: "⛔" } as const;

export function DocBody({ blocks, ids }: { blocks: DocBlock[]; ids: string[] }) {
  let headingIndex = 0;
  return (
    <div className="space-y-4 text-sm leading-relaxed text-muted">
      {blocks.map((block, index) => {
        switch (block.kind) {
          case "h2": {
            const id = ids[headingIndex++];
            return (
              <h2 key={index} id={id} className="scroll-mt-20 border-b border-border/60 pb-1 pt-3 text-base font-semibold text-fg">
                {block.text}
              </h2>
            );
          }
          case "h3": {
            const id = ids[headingIndex++];
            return (
              <h3 key={index} id={id} className="scroll-mt-20 pt-2 text-sm font-semibold text-fg">
                {block.text}
              </h3>
            );
          }
          case "p":
            return (
              <p key={index}>
                <Inline text={block.text} />
              </p>
            );
          case "ul":
            return (
              <ul key={index} className="list-disc space-y-1 pl-5">
                {block.items.map((item, itemIndex) => (
                  <li key={itemIndex}>
                    <Inline text={item} />
                  </li>
                ))}
              </ul>
            );
          case "ol":
            return (
              <ol key={index} className="list-decimal space-y-1 pl-5">
                {block.items.map((item, itemIndex) => (
                  <li key={itemIndex}>
                    <Inline text={item} />
                  </li>
                ))}
              </ol>
            );
          case "code":
            return (
              <figure key={index} className="space-y-1">
                {block.caption ? <figcaption className="text-[11px] text-muted">{block.caption}</figcaption> : null}
                <pre className="overflow-x-auto rounded-xl border border-border bg-bg/70 p-3 text-[12px] leading-relaxed">
                  <code className="font-mono text-fg/90">{block.code}</code>
                </pre>
              </figure>
            );
          case "note":
            return (
              <div key={index} className={cn("rounded-xl border px-4 py-3", NOTE_STYLES[block.tone ?? "info"])}>
                <p className="text-xs font-semibold text-fg">
                  <span aria-hidden className="mr-1.5">
                    {NOTE_ICON[block.tone ?? "info"]}
                  </span>
                  {block.title ?? "Note"}
                </p>
                <p className="mt-1 text-xs">
                  <Inline text={block.text} />
                </p>
              </div>
            );
          case "table":
            return (
              <div key={index} className="overflow-x-auto rounded-xl border border-border">
                <table className="w-full border-collapse text-left text-xs">
                  <thead className="bg-surface-2/60">
                    <tr>
                      {block.head.map((cell, cellIndex) => (
                        <th key={cellIndex} className="whitespace-nowrap px-3 py-2 font-medium text-fg">
                          <Inline text={cell} />
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {block.rows.map((row, rowIndex) => (
                      <tr key={rowIndex} className="border-t border-border/70">
                        {row.map((cell, cellIndex) => (
                          <td key={cellIndex} className="px-3 py-2 align-top">
                            <Inline text={cell} />
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          default:
            return null;
        }
      })}
    </div>
  );
}
