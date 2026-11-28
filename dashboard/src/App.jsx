import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { api, setToken } from './api.js';

const SEVERITY_ORDER = { critical: 0, high: 1, medium: 2, low: 3 };
const PACK_LABELS = { security: 'Security', api: 'API', ops: 'Operations', scale: 'Scale', jobs: 'Jobs', database: 'Database', other: 'Other' };

function useHashRoute() {
  const [hash, setHash] = useState(window.location.hash || '#/');
  useEffect(() => {
    const onChange = () => setHash(window.location.hash || '#/');
    window.addEventListener('hashchange', onChange);
    return () => window.removeEventListener('hashchange', onChange);
  }, []);
  return hash;
}

function useLoad(loader, deps) {
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const reload = useCallback(() => {
    setState((s) => ({ ...s, loading: true }));
    loader()
      .then((data) => setState({ loading: false, data, error: null }))
      .catch((error) => setState({ loading: false, data: null, error }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(reload, [reload]);
  return { ...state, reload };
}

export default function App() {
  const hash = useHashRoute();
  const [needToken, setNeedToken] = useState(false);
  const scanMatch = hash.match(/^#\/scan\/([\w-]+)/);

  return (
    <div className="shell">
      <header className="topbar">
        <a href="#/" className="brand">
          <span className="logo" aria-hidden="true">✓</span>
          ProofPR
        </a>
        <span className="tagline">Every PR comes with proof</span>
      </header>
      <main className="content">
        {needToken ? (
          <TokenForm onDone={() => setNeedToken(false)} />
        ) : scanMatch ? (
          <ScanDetail id={scanMatch[1]} onAuth={() => setNeedToken(true)} />
        ) : (
          <Home onAuth={() => setNeedToken(true)} />
        )}
      </main>
    </div>
  );
}

function TokenForm({ onDone }) {
  const [value, setValue] = useState('');
  return (
    <section className="card narrow">
      <h2>Dashboard token</h2>
      <p className="muted">This server requires the token set in PROOFPR_DASHBOARD_TOKEN.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setToken(value.trim());
          onDone();
        }}
      >
        <input type="password" value={value} onChange={(e) => setValue(e.target.value)} placeholder="Token" aria-label="Token" />
        <button className="primary">Continue</button>
      </form>
    </section>
  );
}

function Home({ onAuth }) {
  const scans = useLoad(api.scans, []);
  const jobs = useLoad(api.jobs, []);
  useEffect(() => {
    if (scans.error?.status === 401 || jobs.error?.status === 401) onAuth();
  }, [scans.error, jobs.error, onAuth]);
  useEffect(() => {
    const active = (jobs.data || []).some((j) => j.status === 'queued' || j.status === 'running');
    if (!active) return undefined;
    const t = setInterval(() => {
      jobs.reload();
      scans.reload();
    }, 5000);
    return () => clearInterval(t);
  }, [jobs.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const running = (jobs.data || []).filter((j) => j.status === 'queued' || j.status === 'running');
  return (
    <>
      <NewScan onStarted={() => jobs.reload()} />
      <Repositories scans={scans.data || []} />
      {running.length > 0 && (
        <section className="card">
          <h2>In progress</h2>
          <ul className="plain">
            {running.map((j) => (
              <li key={j.id} className="row">
                <span className={`pill ${j.status}`}>{j.status}</span>
                <span className="mono">{j.repo_url}</span>
                <span className="muted">via {j.trigger}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <section className="card">
        <div className="card-head">
          <h2>Scans</h2>
          <button className="ghost" onClick={scans.reload}>Refresh</button>
        </div>
        {scans.loading && !scans.data ? (
          <p className="muted">Loading…</p>
        ) : scans.error ? (
          <p className="error">{scans.error.message}</p>
        ) : (scans.data || []).length === 0 ? (
          <p className="muted">No scans yet. Start one above, or run <code>python -m proofpr scan &lt;repo&gt;</code>.</p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Repository</th>
                <th>When</th>
                <th>Proven</th>
                <th>Fixed</th>
                <th>Score</th>
                <th>Cost</th>
                <th>PR</th>
              </tr>
            </thead>
            <tbody>
              {scans.data.map((s) => (
                <tr key={s.id} onClick={() => (window.location.hash = `#/scan/${s.id}`)} className="clickable">
                  <td className="mono">
                    {shortRepo(s.repo_url)} {s.replay && <span className="pill" title="Scripted replay (python -m proofpr demo)">replay</span>}
                  </td>
                  <td>{when(s.started)}</td>
                  <td>{s.findings}</td>
                  <td>{s.fixed}</td>
                  <td>
                    <ScoreDelta before={s.score_before} after={s.score_after} />
                  </td>
                  <td>${(s.cost_usd || 0).toFixed(2)}</td>
                  <td>
                    {s.pr_url ? (
                      <a href={s.pr_url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
                        Open
                      </a>
                    ) : (
                      <span className="muted">{s.status === 'done' ? '—' : s.status}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  );
}

function Repositories({ scans }) {
  const [editing, setEditing] = useState(null);
  const repos = useMemo(() => {
    const byRepo = new Map();
    [...scans].sort((a, b) => a.started - b.started).forEach((s) => {
      if (!byRepo.has(s.repo_url)) byRepo.set(s.repo_url, []);
      byRepo.get(s.repo_url).push(s);
    });
    return [...byRepo.entries()].map(([url, list]) => ({ url, list, last: list[list.length - 1] }));
  }, [scans]);
  if (!repos.length) return null;
  return (
    <section className="card">
      <h2>Repositories</h2>
      <table className="table">
        <thead>
          <tr>
            <th>Repository</th>
            <th>Scans</th>
            <th>Readiness over time</th>
            <th>Latest</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {repos.map((r) => (
            <React.Fragment key={r.url}>
              <tr>
                <td className="mono">{shortRepo(r.url)}</td>
                <td>{r.list.length}</td>
                <td>
                  <Sparkline points={r.list.flatMap((s) => [s.score_before, s.score_after]).filter((v) => v != null)} />
                </td>
                <td>
                  <ScoreDelta before={r.last.score_before} after={r.last.score_after} />
                </td>
                <td>
                  <button className="ghost" onClick={() => setEditing(editing === r.url ? null : r.url)} aria-expanded={editing === r.url}>
                    Settings
                  </button>
                </td>
              </tr>
              {editing === r.url && (
                <tr>
                  <td colSpan={5}>
                    <RepoSettings repoUrl={r.url} onClose={() => setEditing(null)} />
                  </td>
                </tr>
              )}
            </React.Fragment>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Sparkline({ points }) {
  if (points.length < 2) return <span className="muted">{points[0] ?? '–'}</span>;
  const w = 140;
  const h = 32;
  const step = w / (points.length - 1);
  const y = (v) => h - 3 - (v / 100) * (h - 6);
  const d = points.map((v, i) => `${i === 0 ? 'M' : 'L'}${(i * step).toFixed(1)} ${y(v).toFixed(1)}`).join(' ');
  const last = points[points.length - 1];
  return (
    <svg width={w + 6} height={h} className="spark" role="img" aria-label={`Scores: ${points.join(', ')}`}>
      <path d={d} fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinejoin="round" />
      <circle cx={(points.length - 1) * step} cy={y(last)} r="3" fill="var(--accent)" />
    </svg>
  );
}

const PACKS = ['security', 'api', 'ops', 'scale', 'jobs', 'database'];

function RepoSettings({ repoUrl, onClose }) {
  const loaded = useLoad(() => api.settings(repoUrl), [repoUrl]);
  const [form, setForm] = useState(null);
  const [msg, setMsg] = useState(null);
  useEffect(() => {
    if (loaded.data) setForm({ ...loaded.data, packList: loaded.data.packs ? loaded.data.packs.split(',') : PACKS });
  }, [loaded.data]);
  if (!form) return <p className="muted">Loading…</p>;
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  return (
    <form
      className="settings"
      onSubmit={async (e) => {
        e.preventDefault();
        try {
          const packs = form.packList.length === PACKS.length ? null : form.packList.join(',');
          await api.saveSettings({ repo_url: repoUrl, plan: form.plan, max_cost: Number(form.max_cost), retries: Number(form.retries),
            effort: form.effort, packs, scan_on_push: form.scan_on_push ? 1 : 0 });
          setMsg({ ok: true, text: 'Saved.' });
        } catch (err) {
          setMsg({ ok: false, text: err.message });
        }
      }}
    >
      <label>
        Plan
        <select value={form.plan} onChange={(e) => set('plan', e.target.value)}>
          <option value="free">Find and prove</option>
          <option value="paid">Fix and open PRs</option>
        </select>
      </label>
      <label>
        Spending cap $
        <input type="number" min="0.5" step="0.5" value={form.max_cost} onChange={(e) => set('max_cost', e.target.value)} className="small" />
      </label>
      <label>
        Fix attempts
        <input type="number" min="1" max="10" value={form.retries} onChange={(e) => set('retries', e.target.value)} className="small" />
      </label>
      <label>
        Effort
        <select value={form.effort} onChange={(e) => set('effort', e.target.value)}>
          {['medium', 'high', 'xhigh', 'max'].map((x) => (
            <option key={x} value={x}>{x === 'max' ? 'max (deep mode)' : x}</option>
          ))}
        </select>
      </label>
      <label className="check">
        <input type="checkbox" checked={!!form.scan_on_push} onChange={(e) => set('scan_on_push', e.target.checked)} />
        Scan on every push
      </label>
      <fieldset>
        <legend>Packs</legend>
        {PACKS.map((p) => (
          <label key={p} className="check">
            <input
              type="checkbox"
              checked={form.packList.includes(p)}
              onChange={(e) => set('packList', e.target.checked ? [...form.packList, p] : form.packList.filter((x) => x !== p))}
            />
            {PACK_LABELS[p]}
          </label>
        ))}
      </fieldset>
      <div className="settings-actions">
        <button className="primary">Save</button>
        <button type="button" className="ghost" onClick={onClose}>Close</button>
        {msg && <span className={msg.ok ? 'ok' : 'error'}>{msg.text}</span>}
      </div>
    </form>
  );
}

function NewScan({ onStarted }) {
  const [repo, setRepo] = useState('');
  const [cap, setCap] = useState(5);
  const [plan, setPlan] = useState('paid');
  const [msg, setMsg] = useState(null);
  return (
    <section className="card">
      <h2>Scan a repository</h2>
      <p className="muted">Only scan repositories you own or are allowed to test. The app runs in an isolated sandbox on this machine.</p>
      <form
        className="scan-form"
        onSubmit={async (e) => {
          e.preventDefault();
          setMsg(null);
          try {
            const r = await api.startScan({ repo_url: repo.trim(), max_cost: Number(cap), plan });
            setMsg({ ok: true, text: `Queued as job ${r.job_id}.` });
            setRepo('');
            onStarted();
          } catch (err) {
            setMsg({ ok: false, text: err.message });
          }
        }}
      >
        <input value={repo} onChange={(e) => setRepo(e.target.value)} placeholder="https://github.com/you/your-app" aria-label="Repository URL" required />
        <label>
          Spending cap $
          <input type="number" min="0.5" step="0.5" value={cap} onChange={(e) => setCap(e.target.value)} className="small" />
        </label>
        <label>
          <select value={plan} onChange={(e) => setPlan(e.target.value)} aria-label="Plan">
            <option value="paid">Find, fix and open a PR</option>
            <option value="free">Find and prove only</option>
          </select>
        </label>
        <button className="primary">Start scan</button>
      </form>
      {msg && <p className={msg.ok ? 'ok' : 'error'}>{msg.text}</p>}
    </section>
  );
}

function ScanDetail({ id, onAuth }) {
  const scan = useLoad(() => api.scan(id), [id]);
  const [tab, setTab] = useState('findings');
  useEffect(() => {
    if (scan.error?.status === 401) onAuth();
  }, [scan.error, onAuth]);
  if (scan.loading && !scan.data) return <p className="muted">Loading…</p>;
  if (scan.error) return <p className="error">{scan.error.message}</p>;
  const s = scan.data;
  const findings = [...(s.findings || [])].sort((a, b) => SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity]);
  const fixed = findings.filter((f) => f.status === 'fixed').length;

  return (
    <>
      <a href="#/" className="back">← All scans</a>
      <section className="card hero">
        <div>
          <div className="mono muted">{s.repo_url}</div>
          <h1>
            {findings.length} proven problem{findings.length === 1 ? '' : 's'}, {fixed} fixed
          </h1>
          {s.replay && (
            <p className="replay-note">Scripted replay: the agents' turns were pre-written; Docker, tests and git ran for real.</p>
          )}
          <div className="muted">
            Scan {s.id} · {when(s.started)} · ${(s.cost_usd || 0).toFixed(2)}
            {s.pr_url && (
              <>
                {' · '}
                <a href={s.pr_url} target="_blank" rel="noreferrer">Pull request</a>
              </>
            )}
          </div>
        </div>
        <BigScore before={s.score_before} after={s.score_after} />
      </section>

      <nav className="tabs" role="tablist">
        {[
          ['findings', `Proven (${findings.length})`],
          ['config', `Configuration (${(s.advisories || []).length})`],
          ['leads', `Leads (${(s.hints || []).length})`],
          ['timeline', 'Agent timeline'],
          ['screens', `Screenshots (${(s.screenshots || []).length})`],
          ['report', 'PR text'],
        ].map(([key, label]) => (
          <button key={key} role="tab" aria-selected={tab === key} className={tab === key ? 'tab active' : 'tab'} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </nav>

      {tab === 'findings' && (
        <>
          <PackScores before={s.score_before} after={s.score_after} />
          {findings.length === 0 && <p className="muted card">No proven problems.</p>}
          {findings.map((f) => (
            <FindingCard key={f.id} f={f} />
          ))}
        </>
      )}
      {tab === 'config' && <Advisories items={s.advisories || []} />}
      {tab === 'leads' && <Leads items={s.hints || []} />}
      {tab === 'timeline' && <Timeline id={id} />}
      {tab === 'screens' && (
        <section className="shots">
          {(s.screenshots || []).map((rel) => (
            <figure key={rel} className="card">
              <img src={api.fileUrl(id, rel)} alt={rel} loading="lazy" />
              <figcaption className="mono muted">{rel.split('/').pop()}</figcaption>
            </figure>
          ))}
        </section>
      )}
      {tab === 'report' && (
        <section className="card">
          <pre className="report">{s.report}</pre>
        </section>
      )}
      <DangerZone id={id} />
    </>
  );
}

function FindingCard({ f }) {
  const [open, setOpen] = useState(false);
  return (
    <article className={`card finding sev-${f.severity}`}>
      <div className="finding-head">
        <span className={`sev ${f.severity}`}>{f.severity}</span>
        <h3>
          {f.id}. {f.title}
        </h3>
        <span className={`pill ${f.status}`}>{f.status === 'fixed' ? 'fixed + verified' : f.status}</span>
      </div>
      <p>{f.explanation}</p>
      <p className="muted mono">
        {f.check} · {f.location}
      </p>
      {f.fix_summary && (
        <p>
          <strong>Fix:</strong> {f.fix_summary}
        </p>
      )}
      <button className="ghost" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? 'Hide proof' : 'Show proof'}
      </button>
      {open && (
        <div className="proof">
          <div>
            <h4>Before the fix: the test failed</h4>
            <pre>{tail(f.proof_output, 2500)}</pre>
          </div>
          {f.fixed_output && (
            <div>
              <h4>After the fix: the same test passes</h4>
              <pre>{tail(f.fixed_output, 1200)}</pre>
            </div>
          )}
          {f.technical_details && (
            <div>
              <h4>Technical details</h4>
              <p>{f.technical_details}</p>
            </div>
          )}
        </div>
      )}
    </article>
  );
}

function Advisories({ items }) {
  if (!items.length) return <p className="card muted">No configuration findings.</p>;
  return (
    <section className="card">
      <table className="table">
        <thead>
          <tr>
            <th>Finding</th>
            <th>Severity</th>
            <th>Evidence</th>
            <th>What to do</th>
          </tr>
        </thead>
        <tbody>
          {items.map((a, i) => (
            <tr key={i}>
              <td>
                <strong>{a.title}</strong>
                <div className="muted">{a.explanation}</div>
              </td>
              <td>
                <span className={`sev ${a.severity}`}>{a.severity}</span>
              </td>
              <td className="mono small-text">{a.evidence}</td>
              <td>{a.recommendation}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Leads({ items }) {
  return (
    <section className="card">
      <p className="muted">Deterministic leads handed to the Tester. They are suspicions; only proven findings are reported.</p>
      <ul className="plain">
        {items.map((h, i) => (
          <li key={i} className="row">
            <span className="pill">{h.check}</span>
            <span className="mono small-text">{h.where}</span>
            <span className="muted small-text">{h.evidence}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Timeline({ id }) {
  const trace = useLoad(() => api.trace(id), [id]);
  const [agent, setAgent] = useState('all');
  const events = trace.data || [];
  const agents = useMemo(() => [...new Set(events.map((e) => e.agent).filter(Boolean))], [events]);
  const costs = useMemo(() => {
    const out = {};
    events.filter((e) => e.kind === 'model_call').forEach((e) => {
      out[e.agent] = (out[e.agent] || 0) + (e.cost_usd || 0);
    });
    return out;
  }, [events]);
  if (trace.loading && !trace.data) return <p className="muted">Loading…</p>;
  const shown = events.filter((e) => agent === 'all' || e.agent === agent).filter((e) => e.kind !== 'agent_start' || agent !== 'all');
  return (
    <section className="card">
      <div className="agent-chips">
        <button className={agent === 'all' ? 'chip active' : 'chip'} onClick={() => setAgent('all')}>
          All
        </button>
        {agents.map((a) => (
          <button key={a} className={agent === a ? 'chip active' : 'chip'} onClick={() => setAgent(a)}>
            {a} <span className="muted">${(costs[a] || 0).toFixed(2)}</span>
          </button>
        ))}
      </div>
      <ol className="timeline">
        {shown.map((e, i) => (
          <TimelineItem key={i} e={e} />
        ))}
      </ol>
    </section>
  );
}

function TimelineItem({ e }) {
  const [open, setOpen] = useState(false);
  const t = new Date(e.ts * 1000).toLocaleTimeString();
  if (e.kind === 'log') return <li className="tl log"><span className="muted">{t}</span> {e.message}</li>;
  if (e.kind === 'model_call') {
    return (
      <li className="tl model">
        <span className="muted">{t}</span> <strong>{e.agent}</strong> thought ({e.seconds}s, {e.output_tokens} tokens out, ${e.cost_usd?.toFixed(3)})
        {(e.thinking || []).length > 0 && (
          <button className="link" onClick={() => setOpen(!open)}>{open ? 'hide' : 'reasoning'}</button>
        )}
        {open && <pre>{(e.thinking || []).join('\n\n')}</pre>}
      </li>
    );
  }
  if (e.kind === 'tool_call') {
    return (
      <li className={`tl tool ${e.is_error ? 'err' : ''}`}>
        <span className="muted">{t}</span> <strong>{e.agent}</strong> → <code>{e.tool}</code> ({e.seconds}s){e.is_error ? ' · error' : ''}
        <button className="link" onClick={() => setOpen(!open)}>{open ? 'hide' : 'details'}</button>
        {open && (
          <pre>{JSON.stringify(e.input, null, 2)}{'\n\n'}{e.output}</pre>
        )}
      </li>
    );
  }
  if (e.kind === 'app_crash') return <li className="tl err"><span className="muted">{t}</span> The app crashed and was restarted</li>;
  if (e.kind === 'agent_end') return <li className="tl"><span className="muted">{t}</span> <strong>{e.agent}</strong> finished: {e.status}</li>;
  return null;
}

function PackScores({ before, after }) {
  if (!before) return null;
  const packs = Object.keys(before).filter((k) => k !== 'overall');
  return (
    <section className="card packs">
      {packs.map((p) => (
        <div key={p} className="pack">
          <div className="pack-name">{PACK_LABELS[p] || p}</div>
          <div className="bar" aria-label={`${p} ${before[p]} to ${after?.[p]}`}>
            <div className="bar-after" style={{ width: `${after?.[p] ?? before[p]}%` }} />
            <div className="bar-before" style={{ width: `${before[p]}%` }} />
          </div>
          <div className="pack-num">
            {before[p]} → <strong>{after?.[p] ?? before[p]}</strong>
          </div>
        </div>
      ))}
    </section>
  );
}

function BigScore({ before, after }) {
  const b = typeof before === 'object' ? before?.overall : before;
  const a = typeof after === 'object' ? after?.overall : after;
  return (
    <div className="bigscore" aria-label={`Production readiness ${b} to ${a} out of 100`}>
      <div className="muted">Production readiness</div>
      <div className="nums">
        <span className="before">{b ?? '–'}</span>
        <span className="arrow">→</span>
        <span className={`after ${tone(a)}`}>{a ?? '–'}</span>
      </div>
      <div className="muted">out of 100</div>
    </div>
  );
}

function ScoreDelta({ before, after }) {
  if (before == null) return <span className="muted">–</span>;
  return (
    <span>
      {before} → <strong className={tone(after)}>{after}</strong>
    </span>
  );
}

function DangerZone({ id }) {
  const [confirming, setConfirming] = useState(false);
  return (
    <section className="danger">
      {confirming ? (
        <>
          <span>Delete this scan, its evidence and its records?</span>
          <button
            className="danger-btn"
            onClick={async () => {
              await api.deleteScan(id);
              window.location.hash = '#/';
            }}
          >
            Delete
          </button>
          <button className="ghost" onClick={() => setConfirming(false)}>Cancel</button>
        </>
      ) : (
        <button className="ghost" onClick={() => setConfirming(true)}>Delete scan data</button>
      )}
    </section>
  );
}

function tone(score) {
  if (score == null) return '';
  return score >= 80 ? 'good' : score >= 50 ? 'warn' : 'bad';
}

function shortRepo(url) {
  return (url || '').replace(/^https:\/\/github\.com\//, '');
}

function when(ts) {
  return ts ? new Date(ts * 1000).toLocaleString() : '';
}

function tail(text, n) {
  if (!text) return '';
  return text.length > n ? '…\n' + text.slice(-n) : text;
}
