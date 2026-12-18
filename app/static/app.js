const { useEffect, useMemo, useState } = React;

const BLOCK_SLOTS = Array.from({ length: 96 }, (_, i) => {
  const startH = String(Math.floor((i * 15) / 60)).padStart(2, "0");
  const startM = String((i * 15) % 60).padStart(2, "0");
  const endIdx = i + 1;
  const endH = endIdx === 96 ? "24" : String(Math.floor((endIdx * 15) / 60)).padStart(2, "0");
  const endM = endIdx === 96 ? "00" : String((endIdx * 15) % 60).padStart(2, "0");
  const value = `${startH}:${startM}`;
  return { value, label: `${value}–${endH}:${endM}` };
});

function formatSlotRange(time) {
  const found = BLOCK_SLOTS.find((s) => s.value === time);
  return found ? found.label : time;
}

function fmtRs(val) {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  const n = Math.round(Number(val));
  const abs = Math.abs(n).toLocaleString("en-IN");
  return n < 0 ? `-₹${abs}` : `₹${abs}`;
}

function fmtSignedRs(val) {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  const n = Math.round(Number(val));
  const abs = Math.abs(n).toLocaleString("en-IN");
  return n > 0 ? `+₹${abs}` : n < 0 ? `-₹${abs}` : "₹0";
}

function fmtPct(val) {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  const sign = val > 0 ? "+" : "";
  return `${sign}${Number(val).toFixed(1)}%`;
}

function renderInlineMarkdown(text) {
  const parts = [];
  const tokenRe = /(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)/g;
  let last = 0;
  let match;
  let key = 0;
  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > last) {
      parts.push(text.slice(last, match.index));
    }
    const tok = match[0];
    if (tok.startsWith("**") && tok.endsWith("**")) {
      parts.push(<strong key={key++}>{renderInlineMarkdown(tok.slice(2, -2))}</strong>);
    } else if (tok.startsWith("*") && tok.endsWith("*")) {
      parts.push(<em key={key++}>{renderInlineMarkdown(tok.slice(1, -1))}</em>);
    } else if (tok.startsWith("`") && tok.endsWith("`")) {
      parts.push(<code key={key++}>{tok.slice(1, -1)}</code>);
    }
    last = tokenRe.lastIndex;
  }
  if (last < text.length) {
    parts.push(text.slice(last));
  }
  return parts;
}

function splitTableRow(line) {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());
}

function isTableSeparator(line) {
  const trimmed = line.trim();
  return /^\|?(\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?$/.test(trimmed);
}

function MarkdownBriefing({ text }) {
  const lines = String(text || "").split(/\r?\n/);
  const blocks = [];
  let i = 0;
  let k = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    if (/^[-*_]{3,}$/.test(trimmed)) {
      blocks.push(<hr key={k++} />);
      i++;
      continue;
    }

    const headingMatch = trimmed.match(/^(#{1,4})\s+(.*)$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const Tag = `h${Math.min(level + 1, 4)}`;
      blocks.push(<Tag key={k++}>{renderInlineMarkdown(headingMatch[2])}</Tag>);
      i++;
      continue;
    }

    if (trimmed.includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const headers = splitTableRow(trimmed);
      const sepCells = splitTableRow(lines[i + 1]);
      const aligns = sepCells.map((s) => {
        if (s.startsWith(":") && s.endsWith(":")) return "center";
        if (s.endsWith(":")) return "right";
        return "left";
      });
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim().includes("|")) {
        rows.push(splitTableRow(lines[i]));
        i++;
      }
      blocks.push(
        <div key={k++} style={{ overflowX: "auto" }}>
          <table>
            <thead>
              <tr>
                {headers.map((h, ci) => (
                  <th key={ci} style={{ textAlign: aligns[ci] || "left" }}>
                    {renderInlineMarkdown(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri}>
                  {headers.map((_, ci) => {
                    const cell = r[ci] ?? "";
                    const isNum = /^[₹+\-\d.,%\s/()]+$/.test(cell) && /\d/.test(cell);
                    return (
                      <td
                        key={ci}
                        className={isNum ? "num" : undefined}
                        style={{ textAlign: aligns[ci] || (isNum ? "right" : "left") }}
                      >
                        {renderInlineMarkdown(cell)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    if (/^[-*]\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*]\s+/, ""));
        i++;
      }
      blocks.push(
        <ul key={k++}>
          {items.map((item, idx) => (
            <li key={idx}>{renderInlineMarkdown(item)}</li>
          ))}
        </ul>
      );
      continue;
    }

    if (/^\d+\.\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ""));
        i++;
      }
      blocks.push(
        <ol key={k++}>
          {items.map((item, idx) => (
            <li key={idx}>{renderInlineMarkdown(item)}</li>
          ))}
        </ol>
      );
      continue;
    }

    const paraLines = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{1,4})\s+/.test(lines[i].trim()) &&
      !/^[-*]\s+/.test(lines[i].trim()) &&
      !/^\d+\.\s+/.test(lines[i].trim()) &&
      !/^[-*_]{3,}$/.test(lines[i].trim()) &&
      !(lines[i].trim().includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
    ) {
      paraLines.push(lines[i].trim());
      i++;
    }
    blocks.push(<p key={k++}>{renderInlineMarkdown(paraLines.join(" "))}</p>);
  }

  return <div className="briefing-output">{blocks}</div>;
}

function PriceChart({ blocks, priceCeiling, selectedTime, onSelectTime }) {
  const [hoverIdx, setHoverIdx] = useState(null);
  const W = 920;
  const H = 290;
  const pad = { top: 16, right: 18, bottom: 30, left: 56 };
  const innerW = W - pad.left - pad.right;
  const innerH = H - pad.top - pad.bottom;

  const hasActual = blocks.some((b) => b.actual_price !== null && b.actual_price !== undefined);
  const hasIntervals = blocks.length > 0 && blocks.every(
    (b) => b.price_interval_low != null && b.price_interval_high != null
  );
  const maxVal = useMemo(() => {
    const vals = [priceCeiling || 10000];
    blocks.forEach((b) => {
      if (b.predicted_price != null) vals.push(b.predicted_price);
      if (b.yesterday_price != null) vals.push(b.yesterday_price);
      if (b.actual_price != null) vals.push(b.actual_price);
    });
    return Math.max(...vals, 1000);
  }, [blocks, priceCeiling]);

  const xOf = (i) => pad.left + (i / Math.max(blocks.length - 1, 1)) * innerW;
  const yOf = (v) => pad.top + innerH - (v / maxVal) * innerH;

  const makePath = (key) =>
    blocks
      .map((b, i) => (b[key] != null ? `${i === 0 ? "M" : "L"} ${xOf(i).toFixed(1)} ${yOf(b[key]).toFixed(1)}` : null))
      .filter(Boolean)
      .join(" ");

  const predAreaPath = useMemo(() => {
    const line = makePath("predicted_price");
    if (!line || !blocks.length) return "";
    return `${line} L ${xOf(blocks.length - 1).toFixed(1)} ${yOf(0).toFixed(1)} L ${xOf(0).toFixed(1)} ${yOf(0).toFixed(1)} Z`;
  }, [blocks, maxVal]);

  const intervalAreaPath = useMemo(() => {
    if (!hasIntervals) return "";
    const lower = blocks.map((b, i) => `${i === 0 ? "M" : "L"} ${xOf(i).toFixed(1)} ${yOf(b.price_interval_low).toFixed(1)}`).join(" ");
    const upper = blocks.slice().reverse().map((b, i) => {
      const idx = blocks.length - 1 - i;
      return `L ${xOf(idx).toFixed(1)} ${yOf(b.price_interval_high).toFixed(1)}`;
    }).join(" ");
    return `${lower} ${upper} Z`;
  }, [blocks, maxVal, hasIntervals]);

  const activeIdx = hoverIdx !== null ? hoverIdx : blocks.findIndex((b) => b.time === selectedTime);
  const activeBlock = activeIdx >= 0 ? blocks[activeIdx] : null;
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => Math.round(maxVal * f));

  return (
    <div className="card">
      <div className="chart-header">
        <h3 className="chart-title">96-Block Day-Ahead Price Curve (₹/MWh)</h3>
        <div className="legend">
          <span className="legend-item"><span className="swatch" style={{ background: "#00d084" }} />Predicted</span>
          {hasIntervals && <span className="legend-item"><span className="swatch interval-swatch" />80% empirical interval</span>}
          <span className="legend-item"><span className="swatch" style={{ background: "#64748b" }} />Yesterday</span>
          {hasActual && <span className="legend-item"><span className="swatch" style={{ background: "#e2e8f0" }} />Actual (Replay)</span>}
          <span className="legend-item"><span className="swatch" style={{ background: "#ef4444" }} />Ceiling ({fmtRs(priceCeiling)})</span>
        </div>
      </div>
      <div className="chart-wrap">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          style={{ width: "100%", minWidth: "620px", height: "auto", cursor: "crosshair" }}
          onMouseLeave={() => setHoverIdx(null)}
          onMouseMove={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            const relX = ((e.clientX - rect.left) / rect.width) * W;
            const ratio = Math.min(1, Math.max(0, (relX - pad.left) / innerW));
            setHoverIdx(Math.round(ratio * (blocks.length - 1)));
          }}
          onClick={() => {
            if (hoverIdx !== null && blocks[hoverIdx]) {
              onSelectTime(blocks[hoverIdx].time);
            }
          }}
        >
          <defs>
            <linearGradient id="predFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#00d084" stopOpacity="0.18" />
              <stop offset="100%" stopColor="#00d084" stopOpacity="0.0" />
            </linearGradient>
          </defs>

          {yTicks.map((tv) => (
            <g key={tv}>
              <line x1={pad.left} x2={W - pad.right} y1={yOf(tv)} y2={yOf(tv)} stroke="#151e19" strokeWidth="1" />
              <text x={pad.left - 8} y={yOf(tv) + 4} textAnchor="end" fontSize="10" fontFamily="monospace" fill="#7f8f86">
                ₹{tv.toLocaleString("en-IN")}
              </text>
            </g>
          ))}

          {[0, 12, 24, 36, 48, 60, 72, 84, 95].map((idx) => (
            <g key={idx}>
              <line x1={xOf(idx)} x2={xOf(idx)} y1={pad.top} y2={H - pad.bottom} stroke="#111814" strokeWidth="1" />
              <text x={xOf(idx)} y={H - 8} textAnchor="middle" fontSize="10" fontFamily="monospace" fill="#7f8f86">
                {blocks[idx]?.time || ""}
              </text>
            </g>
          ))}

          <line
            x1={pad.left}
            x2={W - pad.right}
            y1={yOf(priceCeiling)}
            y2={yOf(priceCeiling)}
            stroke="#ef4444"
            strokeDasharray="4,4"
            strokeWidth="1.2"
          />

          {predAreaPath && <path d={predAreaPath} fill="url(#predFill)" />}
          <path d={makePath("yesterday_price")} fill="none" stroke="#64748b" strokeWidth="1.4" strokeDasharray="3,3" />
          {intervalAreaPath && <path d={intervalAreaPath} fill="#00d084" fillOpacity="0.13" stroke="none" />}
          {hasActual && <path d={makePath("actual_price")} fill="none" stroke="#e2e8f0" strokeWidth="1.6" />}
          <path d={makePath("predicted_price")} fill="none" stroke="#00d084" strokeWidth="2.2" />

          {activeBlock && (
            <g>
              <line
                x1={xOf(activeIdx)}
                x2={xOf(activeIdx)}
                y1={pad.top}
                y2={H - pad.bottom}
                stroke="#2f4238"
                strokeWidth="1"
              />
              {activeBlock.predicted_price != null && (
                <circle cx={xOf(activeIdx)} cy={yOf(activeBlock.predicted_price)} r="4" fill="#00d084" stroke="#050706" strokeWidth="1.5" />
              )}
            </g>
          )}
        </svg>
      </div>
      {activeBlock && (
        <div className="tooltip-box">
          <span>BLK <strong>{activeBlock.time_range || formatSlotRange(activeBlock.time)}</strong></span>
          <span>PRED <strong style={{ color: "#00d084" }}>{fmtRs(activeBlock.predicted_price)}</strong></span>
          {activeBlock.price_interval_low != null && activeBlock.price_interval_high != null && (
            <span>80% BAND <strong>{fmtRs(activeBlock.price_interval_low)}–{fmtRs(activeBlock.price_interval_high)}</strong></span>
          )}
          <span>YEST <strong>{fmtRs(activeBlock.yesterday_price)}</strong></span>
          {activeBlock.actual_price != null && <span>ACT <strong>{fmtRs(activeBlock.actual_price)}</strong></span>}
          <span>CAP RISK <strong>{(activeBlock.cap_probability * 100).toFixed(0)}%</strong></span>
          <span>
            RISE PROB{" "}
            <strong>
              {activeBlock.yesterday_at_ceiling || activeBlock.rise_probability == null
                ? "N/A (at ceiling)"
                : `${(activeBlock.rise_probability * 100).toFixed(0)}%`}
            </strong>
          </span>
          <span className="hint">Click curve to inspect block</span>
        </div>
      )}
    </div>
  );
}

function ProbabilityChart({ blocks }) {
  const W = 920;
  const H = 190;
  const pad = { top: 14, right: 18, bottom: 28, left: 56 };
  const innerW = W - pad.left - pad.right;
  const innerH = H - pad.top - pad.bottom;

  const xOf = (i) => pad.left + (i / Math.max(blocks.length - 1, 1)) * innerW;
  const yOf = (v) => pad.top + innerH - v * innerH;

  const makePath = (key) => {
    let segOpen = false;
    return blocks
      .map((b, i) => {
        const val = b[key];
        if (val === null || val === undefined) {
          segOpen = false;
          return null;
        }
        const cmd = segOpen ? "L" : "M";
        segOpen = true;
        return `${cmd} ${xOf(i).toFixed(1)} ${yOf(val).toFixed(1)}`;
      })
      .filter(Boolean)
      .join(" ");
  };

  return (
    <div className="card">
      <div className="chart-header">
        <h3 className="chart-title">Cap Risk &amp; Above-Yesterday Probability</h3>
        <div className="legend">
          <span className="legend-item"><span className="swatch" style={{ background: "#ef4444" }} />Cap Risk (P ≥ ₹10,000)</span>
          <span className="legend-item"><span className="swatch" style={{ background: "#00d084" }} />Above Yesterday</span>
        </div>
      </div>
      <div className="chart-wrap">
        <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", minWidth: "620px", height: "auto" }}>
          {[0, 0.5, 1].map((tv) => (
            <g key={tv}>
              <line
                x1={pad.left}
                x2={W - pad.right}
                y1={yOf(tv)}
                y2={yOf(tv)}
                stroke={tv === 0.5 ? "#27362e" : "#151e19"}
                strokeDasharray={tv === 0.5 ? "3,3" : undefined}
                strokeWidth="1"
              />
              <text x={pad.left - 8} y={yOf(tv) + 4} textAnchor="end" fontSize="10" fontFamily="monospace" fill="#7f8f86">
                {Math.round(tv * 100)}%
              </text>
            </g>
          ))}
          {[0, 12, 24, 36, 48, 60, 72, 84, 95].map((idx) => (
            <text key={idx} x={xOf(idx)} y={H - 6} textAnchor="middle" fontSize="10" fontFamily="monospace" fill="#7f8f86">
              {blocks[idx]?.time || ""}
            </text>
          ))}
          <path d={makePath("rise_probability")} fill="none" stroke="#00d084" strokeWidth="1.8" />
          <path d={makePath("cap_probability")} fill="none" stroke="#ef4444" strokeWidth="1.9" />
        </svg>
      </div>
    </div>
  );
}

function ReliabilityCurve({ calibration }) {
  const pts = (calibration || []).filter((r) => r.mean_predicted_prob != null && r.share_actually_at_cap != null);
  const W = 380;
  const H = 220;
  const pad = { top: 14, right: 16, bottom: 30, left: 44 };
  const iw = W - pad.left - pad.right;
  const ih = H - pad.top - pad.bottom;
  const xOf = (v) => pad.left + v * iw;
  const yOf = (v) => pad.top + ih - v * ih;
  const path = pts.map((p, i) => `${i === 0 ? "M" : "L"} ${xOf(p.mean_predicted_prob).toFixed(1)} ${yOf(p.share_actually_at_cap).toFixed(1)}`).join(" ");

  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height: "auto", marginTop: 10 }}>
      {[0, 0.2, 0.4, 0.6, 0.8, 1.0].map((v) => (
        <g key={v}>
          <line x1={pad.left} x2={W - pad.right} y1={yOf(v)} y2={yOf(v)} stroke="#151e19" strokeWidth="1" />
          <line x1={xOf(v)} x2={xOf(v)} y1={pad.top} y2={H - pad.bottom} stroke="#151e19" strokeWidth="1" />
          <text x={pad.left - 6} y={yOf(v) + 3} textAnchor="end" fontSize="9" fontFamily="monospace" fill="#7f8f86">
            {Math.round(v * 100)}%
          </text>
          <text x={xOf(v)} y={H - 10} textAnchor="middle" fontSize="9" fontFamily="monospace" fill="#7f8f86">
            {Math.round(v * 100)}%
          </text>
        </g>
      ))}
      <line x1={xOf(0)} y1={yOf(0)} x2={xOf(1)} y2={yOf(1)} stroke="#475569" strokeDasharray="4,4" strokeWidth="1.2" />
      {path && <path d={path} fill="none" stroke="#00d084" strokeWidth="2.2" />}
      {pts.map((p) => (
        <circle
          key={p.predicted_cap_probability}
          cx={xOf(p.mean_predicted_prob)}
          cy={yOf(p.share_actually_at_cap)}
          r="4"
          fill="#00d084"
          stroke="#050706"
          strokeWidth="1.5"
        />
      ))}
    </svg>
  );
}

function ConfusionMatrixBox({ title, cm }) {
  if (!cm) return null;
  return (
    <div className="card" style={{ background: "var(--panel-alt)" }}>
      <div className="chart-header" style={{ marginBottom: 6 }}>
        <span className="kpi-label">{title}</span>
        <span className="hint num">n={cm.eligible_blocks.toLocaleString("en-IN")} | {cm.total_events.toLocaleString("en-IN")} events</span>
      </div>
      <div className="reconcile-bar" style={{ margin: "6px 0 10px 0", background: "var(--bg)" }}>
        <span>Prec <strong style={{ color: "var(--green)" }}>{cm.precision_pct.toFixed(1)}%</strong></span>
        <span>Rec <strong>{cm.recall_pct.toFixed(1)}%</strong></span>
        <span>F1 <strong>{cm.f1_pct.toFixed(1)}%</strong></span>
      </div>
      <table>
        <thead>
          <tr>
            <th>Actual \ Pred</th>
            <th className="num">Pred Event</th>
            <th className="num">Pred No</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>Actual Event</td>
            <td className="num delta-up">TP: {cm.tp.toLocaleString("en-IN")}</td>
            <td className="num delta-down">FN: {cm.fn.toLocaleString("en-IN")}</td>
          </tr>
          <tr>
            <td>Actual No</td>
            <td className="num delta-down">FP: {cm.fp.toLocaleString("en-IN")}</td>
            <td className="num">TN: {cm.tn.toLocaleString("en-IN")}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}
function App() {
  const [meta, setMeta] = useState(null);
  const [selectedDate, setSelectedDate] = useState("");
  const [selectedTime, setSelectedTime] = useState("19:30");
  const [activeTab, setActiveTab] = useState("forecast");

  const [dayData, setDayData] = useState(null);
  const [contextData, setContextData] = useState(null);
  const [blockData, setBlockData] = useState(null);
  const [reliability, setReliability] = useState(null);

  const [apiKey, setApiKey] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [question, setQuestion] = useState("Give me tomorrow's briefing: what should a trader watch for in the day-ahead market?");
  const [briefing, setBriefing] = useState(null);
  const [briefingLoading, setBriefingLoading] = useState(false);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([
      fetch("/api/meta").then((r) => r.json()),
      fetch("/api/reliability").then((r) => r.json()),
    ])
      .then(([m, rel]) => {
        setMeta(m);
        setSelectedDate(m.next_day);
        setReliability(rel);
      })
      .catch((e) => setError(`Failed to load metadata: ${e.message}`));
  }, []);

  useEffect(() => {
    if (!selectedDate) return;
    setLoading(true);
    setError("");
    Promise.all([
      fetch(`/api/forecast/day?date=${encodeURIComponent(selectedDate)}`).then(async (r) => {
        if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
        return r.json();
      }),
      fetch(`/api/market-context?date=${encodeURIComponent(selectedDate)}`).then(async (r) => {
        if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
        return r.json();
      }),
    ])
      .then(([d, ctx]) => {
        setDayData(d);
        setContextData(ctx);
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [selectedDate]);

  useEffect(() => {
    if (!selectedDate || !selectedTime) return;
    fetch(`/api/forecast/block?time=${encodeURIComponent(selectedTime)}&date=${encodeURIComponent(selectedDate)}`)
      .then(async (r) => {
        if (!r.ok) throw new Error((await r.json()).detail || r.statusText);
        return r.json();
      })
      .then(setBlockData)
      .catch((e) => setError(e.message));
  }, [selectedDate, selectedTime]);

  async function handleRunAgent(customQ) {
    const q = (customQ ?? question).trim();
    if (!q) return;
    setBriefingLoading(true);
    setBriefing(null);
    setError("");
    try {
      const resp = await fetch("/api/agent/briefing", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: q, api_key: apiKey || null }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "Agent request failed");
      setBriefing(data);
    } catch (e) {
      setError(e.message);
    } finally {
      setBriefingLoading(false);
    }
  }

  const summary = dayData?.day_summary;
  const pctVsYest =
    summary && summary.yesterday_mean_price
      ? ((summary.predicted_mean_price / summary.yesterday_mean_price - 1) * 100)
      : null;
  const maeChangeVsPersistence = reliability?.price_mae_change_vs_same_block_yesterday_pct;
  const hasPersistenceSkill = maeChangeVsPersistence != null && Number.isFinite(Number(maeChangeVsPersistence));

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-tag"><span className="brand-dot" />IEX DAM TERMINAL</div>
          <h1>Day-Ahead Forecaster</h1>
          <p>96-block MCP &amp; Cap Risk Desk</p>
        </div>

        <div className="control-group">
          <label>Target Date</label>
          <input
            type="date"
            value={selectedDate}
            min={meta?.first_day || ""}
            max={meta?.next_day || ""}
            onChange={(e) => setSelectedDate(e.target.value)}
          />
          {meta && (
            <button
              className="btn btn-secondary"
              type="button"
              onClick={() => setSelectedDate(meta.next_day)}
            >
              Next Forecast Day ({meta.next_day})
            </button>
          )}
        </div>

        <div className="control-group">
          <label>15-Min Block Slot</label>
          <select value={selectedTime} onChange={(e) => setSelectedTime(e.target.value)}>
            {BLOCK_SLOTS.map((s) => (
              <option key={s.value} value={s.value}>{s.label}</option>
            ))}
          </select>
        </div>

        <button
          className="btn btn-secondary settings-toggle"
          type="button"
          aria-expanded={settingsOpen}
          aria-controls="agent-settings"
          onClick={() => setSettingsOpen((open) => !open)}
        >
          {settingsOpen ? "Hide Settings" : "Settings"}
        </button>
        {settingsOpen && (
          <div className="control-group settings-panel" id="agent-settings">
            <label htmlFor="agent-api-key">Groq API Key (Agent Only)</label>
            <input
              id="agent-api-key"
              type="password"
              autoComplete="off"
              placeholder={meta?.has_env_api_key ? "Env GROQ_API_KEY active" : "Enter key for this session"}
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
            />
            <span className="hint">Model: {meta?.default_agent_model || "—"}. Key is held in this page only.</span>
          </div>
        )}

        <div className="sidebar-footer">
          <div>DATA END: {meta?.data_end || "—"}</div>
          <div>PRICE CAP: {fmtRs(meta?.price_ceiling || 10000)}/MWh</div>
        </div>
      </aside>

      <main className="main">
        <div className="topbar">
          <div>
            <h2>IEX Day-Ahead Forecast — {selectedDate || "..."}</h2>
            <div className="topbar-sub">
              {contextData ? `${contextData.weekday.toUpperCase()} | ${contextData.is_holiday ? "HOLIDAY" : contextData.is_weekend ? "WEEKEND" : "WEEKDAY"} | ` : ""}
              15-MIN BLOCKS · ₹/MWh
            </div>
          </div>
          <div className="status-badge">
            {dayData?.is_replay_of_past_day ? "REPLAY MODE" : "LIVE FORECAST"}
          </div>
        </div>

        {dayData?.is_replay_of_past_day && (
          <div className="banner replay">
            Historical replay for {dayData.forecast_day}: predictions use only prior-day information and are plotted against actual clearing prices.
          </div>
        )}

        {error && <div className="banner error">{error}</div>}

        {summary && reliability && (
          <div className="comparison-strip">
            <div>
              <span className="kpi-label">Persistence Reference</span>
              <strong className="num">{fmtPct(pctVsYest)} vs. yesterday’s mean</strong>
            </div>
            <div>
              <span className="kpi-label">Out-of-Sample Skill</span>
              <strong className={`num ${hasPersistenceSkill && maeChangeVsPersistence <= 0 ? "delta-up" : "delta-down"}`}>
                {!hasPersistenceSkill
                  ? "Unavailable"
                  : maeChangeVsPersistence <= 0
                    ? `${Math.abs(maeChangeVsPersistence).toFixed(1)}% lower MAE`
                    : `${maeChangeVsPersistence.toFixed(1)}% higher MAE`}
              </strong>
              <span className="hint">vs. same-block-yesterday baseline</span>
            </div>
          </div>
        )}

        {summary && (
          <div className="kpi-grid">
            <div className="card kpi-card accent">
              <div className="kpi-label">Predicted Mean MCP (₹/MWh)</div>
              <div className="kpi-value">{fmtRs(summary.predicted_mean_price)}</div>
              <div className="kpi-sub">
                Yest: <span className="num">{fmtRs(summary.yesterday_mean_price)}</span>{" "}
                <span className={`num ${pctVsYest >= 0 ? "delta-up" : "delta-down"}`}>({fmtPct(pctVsYest)})</span>
              </div>
            </div>
            <div className="card kpi-card">
              <div className="kpi-label">Expected Cap Blocks</div>
              <div className="kpi-value">{summary.expected_blocks_at_cap_of_96} / 96</div>
              <div className="kpi-sub">Ceiling: <span className="num">{fmtRs(dayData.price_ceiling)}</span>/MWh</div>
            </div>
            <div className="card kpi-card">
              <div className="kpi-label">Peak Price Block</div>
              <div className="kpi-value">{fmtRs(summary.highest_predicted_block.price)}</div>
              <div className="kpi-sub num">
                {summary.highest_predicted_block.time} · {(summary.highest_predicted_block.cap_risk * 100).toFixed(0)}% cap risk
              </div>
            </div>
            <div className="card kpi-card">
              <div className="kpi-label">Trough Price Block</div>
              <div className="kpi-value">{fmtRs(summary.lowest_predicted_block.price)}</div>
              <div className="kpi-sub num">{summary.lowest_predicted_block.time}</div>
            </div>
            {contextData && (
              <div className="card kpi-card">
                <div className="kpi-label">Prior-Day Bid Ratio</div>
                <div className="kpi-value">{contextData.yesterday_avg_buy_to_sell_bid_ratio}x</div>
                <div className="kpi-sub num">
                  Unmet: {(contextData.yesterday_avg_share_of_demand_unmet * 100).toFixed(1)}% | Cap share: {(contextData.yesterday_share_of_blocks_at_cap * 100).toFixed(1)}%
                </div>
              </div>
            )}
          </div>
        )}

        <div className="tabs">
          <button className={`tab-btn ${activeTab === "forecast" ? "active" : ""}`} onClick={() => setActiveTab("forecast")}>
            96-Block Forecast
          </button>
          <button className={`tab-btn ${activeTab === "block" ? "active" : ""}`} onClick={() => setActiveTab("block")}>
            Block Drivers ({formatSlotRange(selectedTime)})
          </button>
          <button className={`tab-btn ${activeTab === "agent" ? "active" : ""}`} onClick={() => setActiveTab("agent")}>
            AI Trader Briefing
          </button>
          <button className={`tab-btn ${activeTab === "reliability" ? "active" : ""}`} onClick={() => setActiveTab("reliability")}>
            Model Reliability
          </button>
        </div>

        {loading && <div className="card">Loading day-ahead forecast...</div>}

        {!loading && dayData && activeTab === "forecast" && (
          <>
            <PriceChart
              blocks={dayData.blocks}
              priceCeiling={dayData.price_ceiling}
              selectedTime={selectedTime}
              onSelectTime={(t) => {
                setSelectedTime(t);
                setActiveTab("block");
              }}
            />
            <div className="hint uncertainty-note">
              {dayData.uncertainty?.available
                ? `The shaded band is an empirical 80% interval from ${dayData.uncertainty.calibration_days} prior out-of-sample days through ${dayData.uncertainty.calibrated_through}; it is not a guaranteed range.`
                : "Empirical price interval unavailable: at least 30 prior out-of-sample calibration days are required."}
            </div>
            <ProbabilityChart blocks={dayData.blocks} />
            {contextData && (
              <div className="context-strip">
                <div>
                  <span className="kpi-label">Prior-Day Market Context</span>
                  <strong className="num">
                    Bid ratio {contextData.yesterday_avg_buy_to_sell_bid_ratio}x
                  </strong>
                </div>
                <div><span className="kpi-label">Unmet Demand · D-1</span><strong className="num">{(contextData.yesterday_avg_share_of_demand_unmet * 100).toFixed(1)}%</strong></div>
                <div><span className="kpi-label">Blocks at Cap · D-1</span><strong className="num">{(contextData.yesterday_share_of_blocks_at_cap * 100).toFixed(1)}%</strong></div>
                <p className="hint">Context is from the prior day only; forecast-day weather, demand, and renewable-generation forecasts are not available to this model.</p>
              </div>
            )}
            <div className="card">
              <h3 className="chart-title" style={{ marginBottom: 10 }}>3-Hour Window Summary</h3>
              <div style={{ overflowX: "auto" }}>
                <table>
                  <thead>
                    <tr>
                      <th>Window</th>
                      <th className="num">Yest Mean</th>
                      <th className="num">Pred Mean</th>
                      <th className="num">Delta</th>
                      <th>Cap Risk</th>
                      <th className="num">Cap Blocks (&gt;50%)</th>
                      <th className="num">Above Yest</th>
                    </tr>
                  </thead>
                  <tbody>
                    {dayData.windows.map((w) => (
                      <tr key={w.window}>
                        <td className="num"><strong>{w.window}</strong></td>
                        <td className="num">{fmtRs(w.yesterday_mean_price)}</td>
                        <td className="num">{fmtRs(w.predicted_mean_price)}</td>
                        <td className={`num ${w.change_vs_yesterday_pct >= 0 ? "delta-up" : "delta-down"}`}>
                          {fmtPct(w.change_vs_yesterday_pct)}
                        </td>
                        <td>
                          <span className={`pill ${w.cap_risk_mean >= 0.85 ? "high" : w.cap_risk_level}`}>
                            {w.cap_risk_mean >= 0.85 ? "CAP-BOUND" : w.cap_risk_level} ({(w.cap_risk_mean * 100).toFixed(0)}%)
                          </span>
                        </td>
                        <td className="num">{w.blocks_likely_at_cap_of_12} / 12</td>
                        <td className="num">{w.blocks_likely_above_yesterday_of_12} / 12</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        )}

        {activeTab === "block" && blockData && (() => {
          const contribs = blockData.top_contributions || [];
          const rows = [
            ...contribs.map((c) => ({
              key: c.feature,
              label: c.label,
              value: c.value_formatted,
              delta: c.contribution_rs,
            })),
            ...(blockData.other_features_count > 0
              ? [{
                  key: "__other__",
                  label: `Remaining ${blockData.other_features_count} features (net)`,
                  value: "aggregated",
                  delta: blockData.other_features_net || 0,
                }]
              : []),
            ...(Math.abs(blockData.cap_clip_adjustment || 0) >= 0.5
              ? [{
                  key: "__cap_clip__",
                  label: "Price ceiling clip (₹10,000 cap)",
                  value: "capped",
                  delta: blockData.cap_clip_adjustment,
                }]
              : []),
          ];
          const maxAbs = Math.max(1, ...rows.map((r) => Math.abs(r.delta)));

          return (
            <div className="card">
              <div className="chart-header">
                <h3 className="chart-title">Block {blockData.block} — {blockData.forecast_day}</h3>
                <span className="status-badge">{blockData.attribution_method || "TreeSHAP (LightGBM pred_contrib)"}</span>
              </div>

              {blockData.ceiling_censoring_note && (
                <div className="banner replay" style={{ marginTop: 8 }}>
                  {blockData.ceiling_censoring_note}
                </div>
              )}

              <div className="kpi-grid" style={{ marginTop: 12 }}>
                <div className="card" style={{ background: "var(--panel-alt)" }}>
                  <div className="kpi-label">Predicted Price</div>
                  <div className="kpi-value">{fmtRs(blockData.predicted_price)}</div>
                  <div className="kpi-sub num">
                    Yesterday: {fmtRs(blockData.yesterday_same_block_price)} ({fmtSignedRs(blockData.predicted_delta)})
                  </div>
                </div>
                <div className="card" style={{ background: "var(--panel-alt)" }}>
                  <div className="kpi-label">Cap Risk</div>
                  <div className="kpi-value">{(blockData.cap_risk_probability * 100).toFixed(0)}%</div>
                  <div className="kpi-sub"><span className={`pill ${blockData.cap_risk_level}`}>{blockData.cap_risk_level}</span></div>
                </div>
                <div className="card" style={{ background: "var(--panel-alt)" }}>
                  <div className="kpi-label">Prob. Above Yesterday</div>
                  <div className="kpi-value">
                    {blockData.yesterday_at_ceiling || blockData.probability_above_yesterday == null
                      ? "N/A"
                      : `${(blockData.probability_above_yesterday * 100).toFixed(0)}%`}
                  </div>
                  <div className="kpi-sub">
                    {blockData.yesterday_at_ceiling
                      ? "At ₹10,000 ceiling (rise impossible)"
                      : "LightGBM direction classifier"}
                  </div>
                </div>
              </div>

              <h4 style={{ marginTop: 16, marginBottom: 4, fontSize: "0.88rem" }}>
                Full Price Delta Reconciliation ({blockData.attribution_method || "TreeSHAP"})
              </h4>
              <div className="reconcile-bar">
                <span>Yest <strong>{fmtRs(blockData.yesterday_same_block_price)}</strong></span>
                <span>+ Base Δ <strong>{fmtSignedRs(blockData.base_delta)}</strong></span>
                <span>+ Up <strong className="delta-up">{fmtSignedRs(blockData.sum_positive_drivers)}</strong></span>
                <span>+ Down <strong className="delta-down">{fmtSignedRs(blockData.sum_negative_drivers)}</strong></span>
                {Math.abs(blockData.cap_clip_adjustment || 0) >= 0.5 && (
                  <span>+ Cap clip <strong className="delta-down">{fmtSignedRs(blockData.cap_clip_adjustment)}</strong></span>
                )}
                <span>= Pred <strong style={{ color: "var(--green)" }}>{fmtRs(blockData.predicted_price)}</strong></span>
              </div>

              <div className="waterfall-list">
                {rows.map((r) => {
                  const pct = Math.min(50, (Math.abs(r.delta) / maxAbs) * 50);
                  const pos = r.delta >= 0;
                  return (
                    <div key={r.key} className="waterfall-row">
                      <span className="wf-label">{r.label}</span>
                      <span className="wf-val">{r.value}</span>
                      <div className="wf-bar-track">
                        <div className="wf-center-line" />
                        <div className={`wf-bar ${pos ? "pos" : "neg"}`} style={{ width: `${pct.toFixed(1)}%` }} />
                      </div>
                      <span className={`wf-delta ${pos ? "delta-up" : "delta-down"}`}>
                        {fmtSignedRs(r.delta)}
                      </span>
                    </div>
                  );
                })}
              </div>

              {blockData.exogenous_context && (
                <div style={{ marginTop: 18 }}>
                  <h4 style={{ marginBottom: 4, fontSize: "0.88rem" }}>Exogenous &amp; Calendar Context</h4>
                  <div className="hint">{blockData.exogenous_context.note}</div>
                  <div className="exo-grid">
                    <div className="exo-cell">
                      <div className="kpi-label">Target Day Type</div>
                      <div className="num">{blockData.exogenous_context.weekday} ({blockData.exogenous_context.day_type})</div>
                    </div>
                    <div className="exo-cell">
                      <div className="kpi-label">D-1 Mean Temp (Delhi)</div>
                      <div className="num">{blockData.exogenous_context.yesterday_temp_mean_c ?? "—"}°C</div>
                    </div>
                    <div className="exo-cell">
                      <div className="kpi-label">D-1 Peak Temp (Delhi)</div>
                      <div className="num">{blockData.exogenous_context.yesterday_temp_max_c ?? "—"}°C</div>
                    </div>
                    <div className="exo-cell">
                      <div className="kpi-label">D-1 Rainfall (Delhi)</div>
                      <div className="num">{blockData.exogenous_context.yesterday_precip_mm ?? "—"} mm</div>
                    </div>
                  </div>
                </div>
              )}
            </div>
          );
        })()}

        {activeTab === "agent" && (
          <div className="card">
            <h3 className="chart-title">AI Trader Briefing</h3>
            <p className="hint" style={{ marginTop: 4 }}>
              Queries the frozen day-ahead models and reliability table via tool calls to produce a structured desk note.
            </p>
            <div className="chip-row">
              {[
                "Give me tomorrow's briefing: what should a trader watch for in the day-ahead market?",
                "Which hours tomorrow are most likely to hit the ₹10,000 price ceiling?",
                "Where is tomorrow's price likely to fall compared to yesterday?",
              ].map((preset) => (
                <button
                  key={preset}
                  type="button"
                  className="chip"
                  onClick={() => {
                    setQuestion(preset);
                    handleRunAgent(preset);
                  }}
                >
                  {preset}
                </button>
              ))}
            </div>
            <div className="control-group">
              <textarea
                rows="3"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
              />
            </div>
            <div style={{ marginTop: 10 }}>
              <button className="btn" disabled={briefingLoading} onClick={() => handleRunAgent()}>
                {briefingLoading ? "Generating Briefing..." : "Run Briefing"}
              </button>
            </div>
            {briefing && <MarkdownBriefing text={briefing.briefing} />}
          </div>
        )}

        {activeTab === "reliability" && reliability && (
          <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            <div className="card">
              <div className="chart-header">
                <div>
                  <h3 className="chart-title">Out-of-Sample Test Performance</h3>
                  <div className="hint num">{reliability.evaluated_on}</div>
                </div>
                <span className="status-badge">No DAM/RTM look-ahead past 12:00 D-1</span>
              </div>

              <table>
                <thead>
                  <tr>
                    <th>Metric</th>
                    <th className="num">Model</th>
                    <th className="num">Same-as-Yesterday (yₜ₋₁)</th>
                    <th className="num">Same-Day-Last-Week (yₜ₋₇)</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Price MAE</td>
                    <td className="num"><strong>{fmtRs(reliability.price_mae_model)}</strong></td>
                    <td className="num">{fmtRs(reliability.price_mae_same_block_yesterday)} ({fmtPct(reliability.price_mae_change_vs_same_block_yesterday_pct)})</td>
                    <td className="num">{fmtRs(reliability.price_mae_same_block_7d)} ({fmtPct(reliability.price_mae_change_vs_same_block_7d_pct)})</td>
                  </tr>
                  <tr>
                    <td>Price RMSE</td>
                    <td className="num"><strong>{fmtRs(reliability.price_rmse_model)}</strong></td>
                    <td className="num">{fmtRs(reliability.price_rmse_same_block_yesterday)} ({fmtPct(reliability.price_rmse_change_vs_same_block_yesterday_pct)})</td>
                    <td className="num">{fmtRs(reliability.price_rmse_same_block_7d)} ({fmtPct(reliability.price_rmse_change_vs_same_block_7d_pct)})</td>
                  </tr>
                  <tr>
                    <td>Direction Accuracy (n={reliability.direction_n_rise_possible?.toLocaleString("en-IN")})</td>
                    <td className="num"><strong>{(reliability.direction_accuracy_where_rise_possible * 100).toFixed(1)}%</strong></td>
                    <td className="num" colSpan="2">
                      Majority-class baseline ({reliability.direction_majority_class_label}): {(reliability.direction_accuracy_majority_baseline * 100).toFixed(1)}%
                      {" "}• Skill lift: <strong className="delta-up">+{reliability.direction_lift_pp} pp</strong>
                    </td>
                  </tr>
                </tbody>
              </table>

              <div className="driver-list" style={{ marginTop: 12 }}>
                <div className="driver-item"><strong>RMSE vs MAE:</strong> {reliability.rmse_vs_mae_note}</div>
                <div className="driver-item"><strong>Seasonal Coverage:</strong> {reliability.seasonal_coverage_note}</div>
                <div className="driver-item"><strong>Leakage Audit:</strong> {reliability.leakage_audit_note}</div>
              </div>
            </div>

            <div className="two-col">
              <ConfusionMatrixBox title="Cap Jumps (Non-Cap → ₹10,000)" cm={reliability.cap_jumps_metrics} />
              <ConfusionMatrixBox title="Cap Falls (₹10,000 → Non-Cap)" cm={reliability.cap_falls_metrics} />
            </div>

            <div className="two-col">
              <div className="card">
                <div className="chart-header">
                  <h3 className="chart-title">Cap Probability Calibration (Even Bins)</h3>
                  <span className="hint num">Brier: {reliability.brier_score} | ECE: {reliability.ece}</span>
                </div>
                <table>
                  <thead>
                    <tr>
                      <th>Prob. Bin</th>
                      <th className="num">Blocks</th>
                      <th className="num">Mean Pred</th>
                      <th className="num">Actual Cap</th>
                      <th className="num">Gap</th>
                    </tr>
                  </thead>
                  <tbody>
                    {reliability.cap_probability_calibration.map((row) => (
                      <tr key={row.predicted_cap_probability}>
                        <td className="num">{row.predicted_cap_probability}</td>
                        <td className="num">{Number(row.blocks).toLocaleString("en-IN")}</td>
                        <td className="num">{row.mean_predicted_prob != null ? `${(row.mean_predicted_prob * 100).toFixed(1)}%` : "—"}</td>
                        <td className="num">{row.share_actually_at_cap != null ? `${(row.share_actually_at_cap * 100).toFixed(1)}%` : "—"}</td>
                        <td className="num">{row.calibration_gap_pp != null ? `${row.calibration_gap_pp > 0 ? "+" : ""}${row.calibration_gap_pp} pp` : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="card">
                <h3 className="chart-title">Reliability Curve</h3>
                <p className="hint">Observed cap share vs. mean predicted probability (dashed = perfect calibration).</p>
                <ReliabilityCurve calibration={reliability.cap_probability_calibration} />
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}

ReactDOM.createRoot(document.getElementById("root")).render(<App />);
