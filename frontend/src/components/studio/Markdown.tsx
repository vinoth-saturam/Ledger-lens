/**
 * A small, safe Markdown renderer for Assistant answers. It builds React elements (never HTML strings), so nothing
 * a model writes can inject markup. Supports: headings, paragraphs, bullet and numbered lists (one nesting level),
 * block quotes, fenced code, tables, rules, **bold**, *italic*, `code`, and http(s) links.
 */
import { Fragment, type ReactNode } from "react";

const INLINE = /(`[^`]+`)|(\*\*[^*]+\*\*|__[^_]+__)|(\*[^*\s][^*]*\*|_[^_\s][^_]*_)|(\[[^\]]+\]\(https?:\/\/[^\s)]+\))/g;

function inline(text: string, key = "i"): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let n = 0;
  for (const m of text.matchAll(INLINE)) {
    const at = m.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    const tok = m[0];
    const k = `${key}${n++}`;
    if (m[1]) out.push(<code key={k}>{tok.slice(1, -1)}</code>);
    else if (m[2]) out.push(<strong key={k}>{inline(tok.slice(2, -2), k)}</strong>);
    else if (m[3]) out.push(<em key={k}>{inline(tok.slice(1, -1), k)}</em>);
    else {
      const [, label, href] = /^\[([^\]]+)\]\((.+)\)$/.exec(tok) ?? [];
      out.push(
        <a key={k} href={href} target="_blank" rel="noreferrer noopener">
          {label}
        </a>,
      );
    }
    last = at + tok.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const BULLET = /^(\s*)[-*•]\s+(.*)$/;
const NUMBER = /^(\s*)\d+[.)]\s+(.*)$/;
const cells = (row: string) => row.replace(/^\s*\|/, "").replace(/\|\s*$/, "").split("|").map((c) => c.trim());
const isDivider = (row: string) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(row);

/** A model sometimes runs a table together on one line ("text | A | B | |---|---| | x | y |"): put each row back on its own line. */
function mendTables(text: string): string {
  return text
    .split("\n")
    .map((line) => {
      // only a line that carries a divider next to other cells; a row or a divider on its own line is already right
      if (isDivider(line) || !/\|\s*:?-{3,}:?\s*\|/.test(line)) return line;
      const at = line.indexOf("|");
      const lead = line.slice(0, at).trim();
      // a row ends where a pipe is followed by space and the next row's pipe: "| |"
      const rows = line.slice(at).replace(/\|\s+\|/g, "|\n|");
      return (lead ? `${lead}\n\n` : "") + rows;
    })
    .join("\n");
}

export function Markdown({ text }: { text: string }) {
  const lines = mendTables(text.replace(/\r\n?/g, "\n")).split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  let b = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
      continue;
    }
    if (/^```/.test(line.trim())) {
      const code: string[] = [];
      i++;
      while (i < lines.length && !/^```/.test(lines[i].trim())) code.push(lines[i++]);
      i++;
      blocks.push(
        <pre key={b++} className="md__code">
          <code>{code.join("\n")}</code>
        </pre>,
      );
      continue;
    }
    const h = /^(#{1,6})\s+(.*)$/.exec(line);
    if (h) {
      blocks.push(
        <p key={b++} className="md__heading">
          {inline(h[2])}
        </p>,
      );
      i++;
      continue;
    }
    if (/^\s*([-*_])\1{2,}\s*$/.test(line)) {
      blocks.push(<hr key={b++} className="md__rule" />);
      i++;
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length && isDivider(lines[i + 1])) {
      const head = cells(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) rows.push(cells(lines[i++]));
      blocks.push(
        <div key={b++} className="md__table">
          <table>
            <thead>
              <tr>
                {head.map((c, j) => (
                  <th key={j}>{inline(c)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, j) => (
                <tr key={j}>
                  {head.map((_, k) => (
                    <td key={k} data-short={(r[k] ?? "").length <= 24 || undefined}>{inline(r[k] ?? "")}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }
    if (/^\s*>/.test(line)) {
      const q: string[] = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ""));
      blocks.push(<blockquote key={b++}>{inline(q.join(" "))}</blockquote>);
      continue;
    }
    if (BULLET.test(line) || NUMBER.test(line)) {
      const ordered = NUMBER.test(line) && !BULLET.test(line);
      type Item = { text: string; sub: string[] };
      const items: Item[] = [];
      while (i < lines.length) {
        const m = BULLET.exec(lines[i]) ?? NUMBER.exec(lines[i]);
        if (!m) break;
        if (m[1].length >= 2 && items.length) items[items.length - 1].sub.push(m[2]);
        else items.push({ text: m[2], sub: [] });
        i++;
      }
      const Tag = ordered ? "ol" : "ul";
      blocks.push(
        <Tag key={b++}>
          {items.map((it, j) => (
            <li key={j}>
              {inline(it.text)}
              {it.sub.length > 0 && (
                <ul>
                  {it.sub.map((s, k) => (
                    <li key={k}>{inline(s)}</li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </Tag>,
      );
      continue;
    }
    const para: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(```|#{1,6}\s|\s*>)/.test(lines[i].trim()) &&
      !BULLET.test(lines[i]) &&
      !NUMBER.test(lines[i])
    )
      para.push(lines[i++]);
    blocks.push(
      <p key={b++}>
        {para.map((p, j) => (
          <Fragment key={j}>
            {j > 0 && <br />}
            {inline(p)}
          </Fragment>
        ))}
      </p>,
    );
  }
  return <div className="md">{blocks}</div>;
}
