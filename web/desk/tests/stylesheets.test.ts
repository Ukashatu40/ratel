// In production every stylesheet is joined into one file, so a block left open in one file swallows the rules of every
// file after it (on 2026-12-09 an unclosed @media hid the Sell SIM, Network and Wallet layouts). The dev server loads
// each file on its own and hides the fault, so it is checked here.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const cssFiles = (dir: string): string[] =>
  readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? cssFiles(path) : name.endsWith(".css") ? [path] : [];
  });

// Every "{" has its "}", counted outside comments and strings, and no "}" comes before its "{".
const unbalanced = (css: string): string | null => {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, "").replace(/"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'/g, '""');
  let depth = 0;
  for (const [i, ch] of [...text].entries()) {
    if (ch === "{") depth++;
    if (ch === "}" && --depth < 0) return `a "}" with no "{" near "${text.slice(Math.max(0, i - 40), i + 1)}"`;
  }
  return depth === 0 ? null : `${depth} block(s) left open`;
};

describe("stylesheets", () => {
  it.each(cssFiles("src").map((f) => [f]))("%s closes every block it opens", (file) => {
    expect(unbalanced(readFileSync(file, "utf8"))).toBeNull();
  });
});
