"use client";

import React, { useState } from "react";

interface SafeMarkdownProps {
  content: string;
  copyLabel: string;
  copiedLabel: string;
}

function renderInlineNodes(text: string): React.ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((segment, idx) => {
    if (segment.startsWith("**") && segment.endsWith("**") && segment.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-slate-900 dark:text-white">
          {segment.slice(2, -2)}
        </strong>
      );
    }
    if (segment.startsWith("`") && segment.endsWith("`") && segment.length > 2) {
      return (
        <code
          key={idx}
          dir="ltr"
          className="rounded bg-slate-200/80 px-1.5 py-0.5 font-mono text-[0.85em] text-emerald-800 dark:bg-slate-800 dark:text-emerald-300"
        >
          {segment.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={idx}>{segment}</React.Fragment>;
  });
}

function CodeBlock({
  lang,
  code,
  copyLabel,
  copiedLabel,
}: {
  lang: string;
  code: string;
  copyLabel: string;
  copiedLabel: string;
}) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div dir="ltr" className="my-3 overflow-hidden rounded-xl border border-slate-300 bg-slate-950 text-slate-100 dark:border-slate-700/80">
      <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900/90 px-3.5 py-1.5 text-xs text-slate-400">
        <span className="font-mono uppercase tracking-wider">{lang || "code"}</span>
        <button
          type="button"
          onClick={handleCopy}
          className="rounded-md border border-slate-700 px-2.5 py-0.5 text-xs font-medium text-slate-200 transition hover:bg-slate-800"
        >
          {copied ? copiedLabel : copyLabel}
        </button>
      </div>
      <pre className="overflow-x-auto p-3.5 font-mono text-xs leading-relaxed text-slate-100">
        <code>{code}</code>
      </pre>
    </div>
  );
}

/**
 * Zero-XSS Markdown Renderer: Builds pure React elements without dangerouslySetInnerHTML.
 */
export function SafeMarkdown({ content, copyLabel, copiedLabel }: SafeMarkdownProps) {
  const blocks = content.split(/```([a-zA-Z0-9_-]*)\n?([\s\S]*?)```/g);
  const elements: React.ReactNode[] = [];

  for (let i = 0; i < blocks.length; i += 3) {
    const prose = blocks[i] ?? "";
    if (prose.trim()) {
      const lines = prose.split("\n");
      let bulletBuffer: string[] = [];

      const flushBullets = (keySuffix: string) => {
        if (bulletBuffer.length === 0) return;
        const snapshot = [...bulletBuffer];
        bulletBuffer = [];
        elements.push(
          <ul key={`ul-${keySuffix}`} className="my-2 list-disc space-y-1 ps-5 leading-relaxed">
            {snapshot.map((item, bIdx) => (
              <li key={bIdx}>{renderInlineNodes(item)}</li>
            ))}
          </ul>
        );
      };

      lines.forEach((rawLine, lIdx) => {
        const line = rawLine.trimEnd();
        const trimmed = line.trim();
        if (!trimmed) {
          flushBullets(`${i}-${lIdx}`);
          return;
        }
        if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
          bulletBuffer.push(trimmed.slice(2));
          return;
        }
        flushBullets(`${i}-${lIdx}`);
        if (trimmed.startsWith("### ")) {
          elements.push(
            <h4 key={`h4-${i}-${lIdx}`} className="mt-3 mb-1 text-sm font-bold text-slate-900 dark:text-white">
              {renderInlineNodes(trimmed.slice(4))}
            </h4>
          );
        } else if (trimmed.startsWith("## ")) {
          elements.push(
            <h3 key={`h3-${i}-${lIdx}`} className="mt-3 mb-1.5 text-base font-bold text-slate-900 dark:text-white">
              {renderInlineNodes(trimmed.slice(3))}
            </h3>
          );
        } else if (trimmed.startsWith("# ")) {
          elements.push(
            <h2 key={`h2-${i}-${lIdx}`} className="mt-3 mb-1.5 text-lg font-bold text-slate-900 dark:text-white">
              {renderInlineNodes(trimmed.slice(2))}
            </h2>
          );
        } else {
          elements.push(
            <p key={`p-${i}-${lIdx}`} className="my-1.5 leading-relaxed">
              {renderInlineNodes(trimmed)}
            </p>
          );
        }
      });
      flushBullets(`${i}-end`);
    }

    if (i + 2 < blocks.length) {
      const lang = blocks[i + 1] ?? "";
      const code = (blocks[i + 2] ?? "").replace(/\n$/, "");
      elements.push(
        <CodeBlock
          key={`code-${i}`}
          lang={lang}
          code={code}
          copyLabel={copyLabel}
          copiedLabel={copiedLabel}
        />
      );
    }
  }

  return <div className="text-sm">{elements}</div>;
}
