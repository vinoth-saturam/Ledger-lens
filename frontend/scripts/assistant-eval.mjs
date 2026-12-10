/*
 * Checks that the Assistant's retrieval finds the right guide for real questions, and stays silent on off-topic ones.
 * Run: npm run assistant:eval   (exits 1 when a question finds the wrong document or an off-topic one finds any)
 *
 * It bundles src/lib/knowledge/{search,guides}.ts and asks each question on the page a person would be on. Add a line
 * here when you add a guide or a question people ask.
 */
import { mkdtempSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { build } from "rolldown";

const root = resolve(import.meta.dirname, "..");
const dir = mkdtempSync(join(tmpdir(), "assistant-eval-"));
const entry = join(dir, "entry.ts");
writeFileSync(
  entry,
  `export { buildIndex, search, MIN_SCORE } from ${JSON.stringify(join(root, "src/lib/knowledge/search.ts"))};
   export { GUIDES } from ${JSON.stringify(join(root, "src/lib/knowledge/guides.ts"))};`,
);
await build({ input: entry, platform: "node", output: { dir, format: "esm", entryFileNames: "bundle.mjs" }, logLevel: "silent" });
const { buildIndex, search, MIN_SCORE, GUIDES } = await import(pathToFileURL(join(dir, "bundle.mjs")).href);
rmSync(entry);

// [question, page, the guide that must come first; "" means nothing should match]
const cases = [
  ["How do I add a Subject Area?", "design", "how-add-subject-area"],
  ["how can i create my own subject area", "design", "how-add-subject-area"],
  ["How do I upload my own data?", "design", "how-upload-data"],
  ["How do I import a dataset", "configure", "how-upload-data"],
  ["How do I test this flow?", "design", "how-test-run"],
  ["how do i go live", "manage", "how-go-live"],
  ["How do I approve a KPI?", "kpis", "how-approve-kpi"],
  ["how do i reject a metric", "kpis", "how-approve-kpi"],
  ["How are KPIs computed?", "kpis", "how-kpi-computed"],
  ["How do I get KPIs for this Subject Area?", "report", "how-get-kpis"],
  ["when is a dispute filed automatically", "report", "rule-auto-file"],
  ["what is the filing limit", "runs", "rule-auto-file"],
  ["what are the finding rules", "report", "rule-finding-order"],
  ["how is store compliance measured", "report", "rule-compliance"],
  ["how do I set up email", "configure", "how-email"],
  ["What does the sandbox do?", "manage", "how-sandbox"],
  ["what is a business area", "design", "concept-subject-area"],
  ["what's the weather in Paris", "design", ""],
  ["tell me a joke", "report", ""],
  ["pizza recipe", "kpis", ""],
];

const index = buildIndex(GUIDES);
let bad = 0;
for (const [q, page, want] of cases) {
  const top = search(index, q, { page, k: 1 })[0];
  const got = top && top.score >= MIN_SCORE ? top.doc.id : "";
  if (got !== want) {
    bad++;
    console.log(`MISS  ${q}  [${page}]  got ${got || "(nothing)"}, want ${want || "(nothing)"}`);
  }
}
console.log(`${cases.length - bad} of ${cases.length} questions found the right guide`);
rmSync(dir, { recursive: true, force: true });
process.exit(bad ? 1 : 0);
