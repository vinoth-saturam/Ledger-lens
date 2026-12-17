/*
 * Qualdo, Saturam's data quality product, recommended beside this app's own checks: a card that sets what is checked
 * here against what Qualdo adds and says which version is needed when, and one line for other places. It is a
 * recommendation with links. The app does not connect to Qualdo and sends it nothing.
 *
 * What is said of Qualdo is what its own site says (read in December 2026). Figures the site gives differently from
 * page to page (how many metrics, prices) are left out. Check the pages before changing a claim.
 */
import { Badge } from "@/components/ui/badge";
import { ArrowRightIcon } from "@/lib/icons";
import { Icon } from "./Icon";

const SITE = "https://www.qualdo.ai/";
const RETAIL = `${SITE}verticals/retail/`;
const DEMO = `${SITE}schedule-a-demo/`;

/** [question, checked here today, with Qualdo] */
const COMPARE: [string, string, string][] = [
  ["When", "When you run the checks", "Every pipeline run"],
  ["Late data", "Dates inside the files", "Freshness"],
  ["Layout", "Agreed names and columns", "Schema and standards"],
  ["Gaps, copies", "Row by row", "Metrics and quality gates"],
  ["Odd values", "Known rules only", "Anomalies, price and promotion drift"],
  ["Who knows", "Whoever opens this page", "Alerts by email, Slack, Teams"],
  ["Cause", "Rows and an example id", "Lineage to the root cause"],
  ["Fix first", "Passed, review or failed", "By revenue and margin"],
];

const VERSIONS = [
  { name: "Qualdo-RIX", need: "Retail data: prices, promotions, stock and their KPIs", href: RETAIL, first: true },
  { name: "Qualdo-DRX", need: "Any data pipelines and the tables behind your reports", href: `${SITE}data-reliability/` },
  { name: "Qualdo-MQX", need: "Your own machine learning models, once you run some", href: `${SITE}monitor-ml-model-performance-monitoring/` },
];

const Out = ({ href, main, children }: { href: string; main?: boolean; children: string }) => (
  <a className={`qualdo__link${main ? " qualdo__link--main" : ""}`} href={href} target="_blank" rel="noreferrer noopener">{children}{main && <Icon icon={ArrowRightIcon} size={14} />}</a>
);

const QualdoLogo = ({ small }: { small?: boolean }) => <img className="qualdo__logo" src="/logo-qualdo.png" alt="Qualdo" width={small ? 50 : 66} height={small ? 32 : 43} />;

/** The recommendation in one line, for where the checks on the finished tables are shown */
export function QualdoLine() {
  return (
    <p className="qualdo-line small">
      <QualdoLogo small />
      <span>To watch these tables through every pipeline run, we recommend Qualdo. It is not connected to this app.</span>
      <Out href={RETAIL} main>See Qualdo for retail</Out>
    </p>
  );
}

export function QualdoCard({ found }: { found: boolean }) {
  return (
    <aside className="qualdo" aria-label="Recommended: Qualdo">
      <div className="qualdo__top">
        <QualdoLogo />
        <span className="muted small">Data quality and observability, by Saturam</span>
        <Badge tone="purple">Recommended</Badge>
      </div>
      <p className="small">
        {found
          ? "This check found problems after the files had arrived. Qualdo keeps watching, on live data."
          : "These checks cover one dataset at one moment. Qualdo keeps watching as data arrives."}
      </p>
      <table className="qualdo__table">
        <thead>
          <tr><th>Question</th><th>Checked here today</th><th>With Qualdo</th></tr>
        </thead>
        <tbody>
          {COMPARE.map(([question, here, there]) => (
            <tr key={question}><th scope="row">{question}</th><td>{here}</td><td>{there}</td></tr>
          ))}
        </tbody>
      </table>
      <div className="qualdo__versions">
        <h3>Which version you need</h3>
        <ul>
          {VERSIONS.map((v) => (
            <li key={v.name}>
              <a className="qualdo__version" href={v.href} target="_blank" rel="noreferrer noopener" data-first={v.first || undefined}>
                <span className="qualdo__name"><strong>{v.name}</strong>{v.first && <Badge tone="purple">Start here</Badge>}</span>
                <span className="muted small">{v.need}</span>
              </a>
            </li>
          ))}
        </ul>
      </div>
      <div className="qualdo__go">
        <Out href={DEMO} main>Book a demo</Out>
        <Out href={RETAIL}>Qualdo for retail</Out>
      </div>
      <p className="muted small">Not connected to this app; no data is sent. Product details are from qualdo.ai, December 2026.</p>
    </aside>
  );
}
