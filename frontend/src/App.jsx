import { useEffect, useState } from "react";

const API_BASE = "";

function PriceChart({ history }) {
  if (!history || history.length < 2) {
    return <p className="muted">Not enough price history to chart.</p>;
  }
  const width = 760;
  const height = 220;
  const pad = 20;
  const closes = history.map((d) => d.close);
  const minP = Math.min(...closes);
  const maxP = Math.max(...closes);
  const span = maxP - minP || 1;

  const points = history
    .map((d, i) => {
      const x = pad + (i / (history.length - 1)) * (width - pad * 2);
      const y = height - pad - ((d.close - minP) / span) * (height - pad * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <svg viewBox={`0 0 ${width} ${height}`} style={{ width: "100%", height: "220px" }}>
      <polyline fill="none" stroke="#38bdf8" strokeWidth="2.2" points={points} />
    </svg>
  );
}

export default function App() {
  const [tab, setTab] = useState("overview");
  const [overview, setOverview] = useState(null);
  const [stocks, setStocks] = useState([]);
  const [query, setQuery] = useState("");
  const [selectedSymbol, setSelectedSymbol] = useState("RELIANCE");
  const [detail, setDetail] = useState(null);
  const [ledger, setLedger] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch(`${API_BASE}/api/overview`)
      .then((r) => r.json())
      .then(setOverview)
      .catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    if (tab !== "stocks") return;
    fetch(`${API_BASE}/api/stocks?q=${encodeURIComponent(query)}&limit=50`)
      .then((r) => r.json())
      .then(setStocks)
      .catch((e) => setError(String(e)));
  }, [tab, query]);

  useEffect(() => {
    if (tab !== "research" || !selectedSymbol) return;
    fetch(`${API_BASE}/api/stocks/${encodeURIComponent(selectedSymbol)}`)
      .then((r) => r.json())
      .then(setDetail)
      .catch((e) => setError(String(e)));
  }, [tab, selectedSymbol]);

  const loadLedger = () => {
    fetch(`${API_BASE}/api/ledger`)
      .then((r) => r.json())
      .then(setLedger)
      .catch((e) => setError(String(e)));
  };

  useEffect(() => {
    if (tab === "ledger") loadLedger();
  }, [tab]);

  const openStock = (sym) => {
    setSelectedSymbol(sym);
    setTab("research");
  };

  const submitDecision = async (recId, decision) => {
    await fetch(`${API_BASE}/api/ledger/${recId}/decision`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ decision }),
    });
    loadLedger();
  };

  return (
    <div className="container">
      <header className="header">
        <div>
          <h2 style={{ margin: 0 }}>Indian Equity Intelligence (NSE)</h2>
          <span className="muted">Research & Decision-Support System (No Auto-Trading)</span>
        </div>
        <nav className="nav">
          <button className={tab === "overview" ? "active" : ""} onClick={() => setTab("overview")}>
            Overview
          </button>
          <button className={tab === "stocks" ? "active" : ""} onClick={() => setTab("stocks")}>
            Stock Discovery
          </button>
          <button className={tab === "research" ? "active" : ""} onClick={() => setTab("research")}>
            Research ({selectedSymbol})
          </button>
          <button className={tab === "ledger" ? "active" : ""} onClick={() => setTab("ledger")}>
            Prediction Ledger
          </button>
        </nav>
      </header>

      {error && <div className="card neg">API Error: {error} (is uvicorn running on :8000?)</div>}

      {tab === "overview" && overview && (
        <>
          <div className="grid">
            <div className="card">
              <div className="muted">Nifty 50 Benchmark</div>
              {overview.nifty50 ? (
                <>
                  <h2 style={{ margin: "8px 0" }}>{overview.nifty50.close_price.toFixed(2)}</h2>
                  <span className={overview.nifty50.daily_change_pct >= 0 ? "pos" : "neg"}>
                    {overview.nifty50.daily_change_pct >= 0 ? "+" : ""}
                    {overview.nifty50.daily_change_pct}% ({overview.nifty50.trade_date})
                  </span>
                </>
              ) : (
                <p className="muted">No benchmark data</p>
              )}
            </div>
            <div className="card">
              <div className="muted">Covered Sample Fundamentals</div>
              <h2 style={{ margin: "8px 0" }}>{overview.top_stocks.length} Equities</h2>
              <span className="muted">Click any stock below to open full research</span>
            </div>
          </div>

          <div className="card">
            <h3>Top Scored Stocks</h3>
            <table>
              <thead>
                <tr>
                  <th>Symbol</th>
                  <th>Company</th>
                  <th>Sector</th>
                  <th>Score</th>
                  <th>ROE</th>
                  <th>P/E</th>
                </tr>
              </thead>
              <tbody>
                {overview.top_stocks.map((s) => (
                  <tr key={s.symbol} className="clickable" onClick={() => openStock(s.symbol)}>
                    <td><strong>{s.symbol}</strong></td>
                    <td>{s.company_name}</td>
                    <td>{s.sector || "-"}</td>
                    <td>{s.fundamental_score ?? "-"}</td>
                    <td>{s.roe != null ? `${(s.roe * 100).toFixed(1)}%` : "-"}</td>
                    <td>{s.pe_ratio != null ? s.pe_ratio.toFixed(1) : "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="card">
            <h3>Recent Market News & Sentiment</h3>
            <table>
              <thead>
                <tr>
                  <th>Headline</th>
                  <th>Source</th>
                  <th>Event</th>
                  <th>Sentiment</th>
                </tr>
              </thead>
              <tbody>
                {overview.recent_news.map((n, i) => (
                  <tr key={i}>
                    <td>
                      <a href={n.url} target="_blank" rel="noreferrer" style={{ color: "#38bdf8" }}>
                        {n.headline}
                      </a>
                    </td>
                    <td className="muted">{n.source}</td>
                    <td><span className="badge">{n.event_type}</span></td>
                    <td className={n.sentiment_label === "positive" ? "pos" : n.sentiment_label === "negative" ? "neg" : "neu"}>
                      {n.sentiment_label} ({n.sentiment_score})
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {tab === "stocks" && (
        <div className="card">
          <h3>Search NSE Equity Universe</h3>
          <input
            className="search"
            placeholder="Search symbol or company name (e.g. TCS, TATA, BANK)..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <table>
            <thead>
              <tr>
                <th>Symbol</th>
                <th>Company</th>
                <th>Series</th>
                <th>Sector</th>
                <th>Score</th>
              </tr>
            </thead>
            <tbody>
              {stocks.map((s) => (
                <tr key={s.symbol} className="clickable" onClick={() => openStock(s.symbol)}>
                  <td><strong>{s.symbol}</strong></td>
                  <td>{s.company_name}</td>
                  <td><span className="badge">{s.series}</span></td>
                  <td>{s.sector || "-"}</td>
                  <td>{s.fundamental_score ?? "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "research" && detail && (
        <>
          <div className="card">
            <h2 style={{ marginTop: 0 }}>
              {detail.evidence.security.company_name} ({detail.evidence.security.symbol})
            </h2>
            <p className="muted">
              Sector: {detail.evidence.security.sector || "Unclassified"} | ISIN:{" "}
              {detail.evidence.security.isin}
            </p>
            <PriceChart history={detail.price_history} />
          </div>

          {detail.recommendation && (
            <div className="card">
              <h3>
                Recommendation: <span className="pos">{detail.recommendation.category}</span> (Score:{" "}
                {detail.recommendation.composite_score}/100)
              </h3>
              <p>
                <strong>Price:</strong> INR {detail.recommendation.reference_price} |{" "}
                <strong>63d Expected Return:</strong>{" "}
                {detail.recommendation.expected_return != null
                  ? `${(detail.recommendation.expected_return * 100).toFixed(2)}%`
                  : "N/A (No promoted ML model)"}{" "}
                | <strong>Confidence:</strong> {detail.recommendation.confidence_level}
              </p>
              <p><strong>Reasons For:</strong> {detail.recommendation.reasons_for.join("; ")}</p>
              <p><strong>Risks / Against:</strong> {detail.recommendation.reasons_against.join("; ")}</p>
              <p className="muted"><strong>Invalidation:</strong> {detail.recommendation.invalidation_conditions}</p>
            </div>
          )}

          {detail.research_report && (
            <div className="card">
              <h3>AI Research Brief ({detail.research_report.llm_model})</h3>
              <p>{detail.research_report.summary}</p>
              <p><strong>Bull Case:</strong> {detail.research_report.bull_case}</p>
              <p><strong>Bear Case:</strong> {detail.research_report.bear_case}</p>
            </div>
          )}
        </>
      )}

      {tab === "ledger" && ledger && (
        <div className="card">
          <h3>Prediction Ledger & Outcomes</h3>
          <p className="muted">
            Evaluated: {ledger.summary.evaluated_count} | Hit Rate:{" "}
            {ledger.summary.hit_rate != null ? `${(ledger.summary.hit_rate * 100).toFixed(1)}%` : "-"} |
            Avg Excess Return:{" "}
            {ledger.summary.avg_excess_return != null
              ? `${(ledger.summary.avg_excess_return * 100).toFixed(2)}%`
              : "-"}
          </p>
          <table>
            <thead>
              <tr>
                <th>ID</th>
                <th>Symbol</th>
                <th>Date</th>
                <th>Category</th>
                <th>Exp Ret</th>
                <th>Actual Ret</th>
                <th>Decision</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {ledger.items.map((item) => (
                <tr key={item.id}>
                  <td>{item.id}</td>
                  <td><strong>{item.symbol}</strong></td>
                  <td>{item.prediction_date}</td>
                  <td>{item.category}</td>
                  <td>{item.expected_return != null ? `${(item.expected_return * 100).toFixed(2)}%` : "N/A"}</td>
                  <td>{item.actual_return != null ? `${(item.actual_return * 100).toFixed(2)}%` : "Pending"}</td>
                  <td><span className="badge">{item.user_decision || "NONE"}</span></td>
                  <td>
                    <button className="small" onClick={() => submitDecision(item.id, "WATCHLIST")}>Watch</button>
                    <button className="small" onClick={() => submitDecision(item.id, "ACCEPTED")}>Accept</button>
                    <button className="small" onClick={() => submitDecision(item.id, "REJECTED")}>Reject</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
