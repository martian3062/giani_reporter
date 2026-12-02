import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownRight, ArrowLeft, ArrowUpRight, ExternalLink, Info, Loader2, RefreshCw } from "lucide-react";
import { Fragment, type ReactNode, useMemo, useState } from "react";
import { Link } from "react-router";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ShaderBackground } from "../components/ShaderBackground";
import { ThemeToggle } from "../components/ThemeToggle";
import { useDesk } from "../DeskContext";
import { useTheme } from "../theme";
import { fmt, HOOK_OPTIONS, type InstaDashboard, instaApi, type Kpi, pct, PILLAR_OPTIONS, type ReelRow, type TagPatch } from "../insta";

const LIGHT = { ink: "#182334", coral: "#ff6246", blue: "#4d97bd", yellow: "#e0b43c", green: "#2e9e75", purple: "#7c6bc4", grid: "#e4ddd0" };
const DARK = { ink: "#c9cdda", coral: "#ff7a5f", blue: "#6fb0d8", yellow: "#e6b73c", green: "#4cc79a", purple: "#a595f0", grid: "#2a2a31" };
const RANGES = [7, 30, 90, 365];

type SortKey = "posted_at" | "views" | "skip_rate" | "avg_watch_s" | "shares" | "saved" | "follows" | "err";

function KpiCard({ label, kpi, format, lowerIsBetter, note }: { label: string; kpi: Kpi; format: (v: number | null) => string; lowerIsBetter?: boolean; note: string }) {
  const change = kpi.change_pct;
  const good = change === null ? null : lowerIsBetter ? change < 0 : change > 0;
  return (
    <article className="ig-kpi">
      <p>{label}</p>
      <strong>{format(kpi.value)}</strong>
      <span className={`ig-change ${good === null ? "" : good ? "is-good" : "is-bad"}`}>
        {change === null ? "no previous data" : (
          <>
            {change >= 0 ? <ArrowUpRight size={13} /> : <ArrowDownRight size={13} />}
            {Math.abs(change).toFixed(1)}% vs previous
          </>
        )}
      </span>
      <small>{note}</small>
    </article>
  );
}

function Panel({ title, note, children, empty }: { title: string; note?: string; children: ReactNode; empty?: boolean }) {
  return (
    <section className="ig-panel">
      <header>
        <h3>{title}</h3>
        {note ? <span>{note}</span> : null}
      </header>
      <div className="ig-panel-body">{empty ? <p className="ig-empty">No data for this range yet. Sync, or widen the date range.</p> : children}</div>
    </section>
  );
}

function Funnel({ stages }: { stages: InstaDashboard["funnel"] }) {
  const top = stages[0]?.value || 0;
  return (
    <div className="ig-funnel">
      {stages.map((s, i) => (
        <Fragment key={s.stage}>
          <div className="ig-funnel-step">
            <div className="ig-funnel-bar" style={{ width: `${top ? Math.max(6, (s.value / top) * 100) : 6}%` }} />
            <strong>{fmt(s.value)}</strong>
            <span>{s.stage}</span>
            <small>{i === 0 ? "100%" : `${pct(s.pct_of_views)} of views`}</small>
          </div>
          {i < stages.length - 1 ? <div className="ig-funnel-arrow">→<small>{pct(stages[i + 1].step_pct)}</small></div> : null}
        </Fragment>
      ))}
    </div>
  );
}

function ReelTable({ rows, onTag }: { rows: ReelRow[]; onTag: (id: string, patch: TagPatch) => void }) {
  const [sort, setSort] = useState<SortKey>("posted_at");
  const [open, setOpen] = useState<string | null>(null);
  const sorted = useMemo(() => {
    const copy = [...rows];
    copy.sort((a, b) => {
      if (sort === "posted_at") return b.posted_at.localeCompare(a.posted_at);
      return ((b[sort] as number | null) ?? -Infinity) - ((a[sort] as number | null) ?? -Infinity);
    });
    return copy;
  }, [rows, sort]);
  const head = (key: SortKey, label: string) => (
    <th scope="col">
      <button type="button" className={sort === key ? "is-sorted" : ""} onClick={() => setSort(key)}>
        {label}
      </button>
    </th>
  );
  if (!rows.length) return <p className="ig-empty">No reels in this range.</p>;
  return (
    <div className="ig-table-wrap">
      <table className="ig-table">
        <thead>
          <tr>
            <th scope="col">Reel</th>
            {head("posted_at", "Date")}
            <th scope="col">Pillar</th>
            <th scope="col">Hook</th>
            <th scope="col">Len (s)</th>
            {head("views", "Views")}
            {head("skip_rate", "Skip %")}
            {head("avg_watch_s", "Avg watch")}
            {head("shares", "Shares")}
            {head("saved", "Saves")}
            {head("follows", "Follows")}
            {head("err", "ERR %")}
            <th scope="col">Leads</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((r) => (
            <Fragment key={r.media_id}>
              <tr className={r.diagnostics.length ? "has-flags" : ""}>
                <td className="ig-reel-cell">
                  {r.thumbnail_url ? <img src={r.thumbnail_url} alt="" loading="lazy" /> : <span className="ig-thumb" />}
                  <div>
                    <a href={r.permalink} target="_blank" rel="noreferrer">{r.title} <ExternalLink size={11} /></a>
                    {r.diagnostics.length ? (
                      <button type="button" className="ig-flag" onClick={() => setOpen(open === r.media_id ? null : r.media_id)}>
                        <Info size={12} /> {r.diagnostics.length} insight{r.diagnostics.length > 1 ? "s" : ""}
                      </button>
                    ) : null}
                  </div>
                </td>
                <td>{r.posted_at ? new Date(r.posted_at).toLocaleDateString("en-IN", { day: "2-digit", month: "short" }) : "—"}</td>
                <td>
                  <select aria-label="Content pillar" value={r.content_pillar} onChange={(e) => onTag(r.media_id, { content_pillar: e.target.value })}>
                    <option value="">—</option>
                    {[...new Set([...PILLAR_OPTIONS, r.content_pillar].filter(Boolean))].map((p) => <option key={p}>{p}</option>)}
                  </select>
                </td>
                <td>
                  <select aria-label="Hook type" value={r.hook_type} onChange={(e) => onTag(r.media_id, { hook_type: e.target.value })}>
                    <option value="">—</option>
                    {[...new Set([...HOOK_OPTIONS, r.hook_type].filter(Boolean))].map((p) => <option key={p}>{p}</option>)}
                  </select>
                </td>
                <td>
                  <input aria-label="Length in seconds" type="number" min={0} defaultValue={r.duration_sec || ""}
                    onBlur={(e) => Number(e.target.value) !== r.duration_sec && onTag(r.media_id, { duration_sec: Number(e.target.value) || 0 })} />
                </td>
                <td>{fmt(r.views)}</td>
                <td className={r.skip_rate !== null && r.skip_rate > 50 ? "is-bad" : ""}>{pct(r.skip_rate)}</td>
                <td>{r.avg_watch_s === null ? "—" : `${r.avg_watch_s.toFixed(1)}s`}</td>
                <td>{fmt(r.shares)}</td>
                <td>{fmt(r.saved)}</td>
                <td>{fmt(r.follows)}</td>
                <td>{pct(r.err)}</td>
                <td>
                  <input aria-label="Leads" type="number" min={0} defaultValue={r.leads || ""}
                    onBlur={(e) => Number(e.target.value) !== r.leads && onTag(r.media_id, { leads: Number(e.target.value) || 0 })} />
                </td>
              </tr>
              {open === r.media_id ? (
                <tr className="ig-diag-row">
                  <td colSpan={13}>
                    <ul>{r.diagnostics.map((d) => <li key={d}>{d}</li>)}</ul>
                    <p>
                      Hook rate {pct(r.hook_rate)} · Watch ratio {pct(r.watch_ratio, 0)} · Views/viewer {r.views_per_viewer ?? "—"} ·
                      Share rate {pct(r.share_rate)} · Save rate {pct(r.save_rate)} · Follow rate {pct(r.follow_rate)} · Link CTR {pct(r.link_ctr)}
                    </p>
                  </td>
                </tr>
              ) : null}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function InstagramDashboard() {
  const { notify } = useDesk();
  const [theme] = useTheme();
  const C = theme === "dark" ? DARK : LIGHT;
  const queryClient = useQueryClient();
  const [days, setDays] = useState(30);
  const [pillar, setPillar] = useState("all");
  const [media, setMedia] = useState("reels");
  const [breakdown, setBreakdown] = useState<"pillar" | "length">("pillar");

  const query = useQuery({
    queryKey: ["insta", days, pillar, media],
    queryFn: () => instaApi.dashboard(days, pillar, media),
    refetchInterval: 120_000,
  });
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["insta"] });
  const sync = useMutation({
    mutationFn: instaApi.sync,
    onSuccess: (r) => {
      if (!r.ok) notify(`Sync failed: ${r.error}`, "error");
      else notify(`Synced ${r.synced} posts${r.warnings?.length ? ` · ${r.warnings[0]}` : ""}`, r.warnings?.length ? "info" : "success");
      refresh();
    },
    onError: (e: Error) => notify(e.message, "error"),
  });
  const tag = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: TagPatch }) => instaApi.tag(id, patch),
    onSuccess: refresh,
    onError: (e: Error) => notify(e.message, "error"),
  });

  const d = query.data;
  const f = d?.formulas;
  const interactionsTotal = d ? Object.values(d.interactions).reduce((a, b) => a + b, 0) : 0;

  return (
    <div className="ig-page">
      <ShaderBackground />
      <header className="ig-header">
        <div className="ig-title">
          <Link to="/reels" className="ig-back" aria-label="Back to the desk"><ArrowLeft size={18} /></Link>
          <div>
            <p>Instagram Reels · Business dashboard</p>
            <h1>@reportergiani</h1>
          </div>
          {d ? <span className="ig-followers">{fmt(d.account.followers)} followers</span> : null}
        </div>
        <div className="ig-controls">
          <label>
            Date range
            <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {RANGES.map((r) => <option key={r} value={r}>Last {r} days</option>)}
            </select>
          </label>
          <label>
            Pillar
            <select value={pillar} onChange={(e) => setPillar(e.target.value)}>
              <option value="all">All pillars</option>
              {(d?.pillars ?? []).map((p) => <option key={p}>{p}</option>)}
              <option value="Untagged">Untagged</option>
            </select>
          </label>
          <label>
            Content
            <select value={media} onChange={(e) => setMedia(e.target.value)}>
              <option value="reels">Reels only</option>
              <option value="all">All posts</option>
            </select>
          </label>
          <ThemeToggle />
          <button type="button" className="ig-sync" onClick={() => sync.mutate()} disabled={sync.isPending}>
            {sync.isPending ? <Loader2 size={15} className="spin" /> : <RefreshCw size={15} />} Sync Instagram
          </button>
          {d?.account.last_sync ? <small>Last sync {new Date(d.account.last_sync).toLocaleString("en-IN", { dateStyle: "short", timeStyle: "short" })}</small> : null}
        </div>
      </header>

      {query.isLoading ? <p className="ig-empty">Loading…</p> : null}
      {query.isError ? <p className="ig-alert">Cannot load the dashboard: {(query.error as Error).message}</p> : null}

      {d && f ? (
        <main className="ig-main">
          {d.data_notes.length ? (
            <p className="ig-alert ig-alert-soft">
              <Info size={14} /> Some metrics are not available yet: {d.data_notes.join(" · ")}. Views, reach, skip rate and watch time
              need the <code>instagram_manage_insights</code> permission on the token. Metrics shown as “—” are unknown, not zero.
            </p>
          ) : null}

          <h2 className="ig-row-title">1 · Executive overview</h2>
          <section className="ig-kpis">
            <KpiCard label="Total views" kpi={d.kpis.views} format={(v) => fmt(v)} note={`${fmt(d.kpis.reels.value)} reels in range`} />
            <KpiCard label="Unique reach" kpi={d.kpis.reach} format={(v) => fmt(v)} note={`views per viewer ${f.views_per_viewer ?? "—"}`} />
            <KpiCard label="Avg skip rate" kpi={d.kpis.avg_skip_rate} format={(v) => pct(v)} lowerIsBetter note={`hook rate ${pct(f.hook_rate)}`} />
            <KpiCard label="New follows" kpi={d.kpis.new_follows} format={(v) => fmt(v)} note={`follow rate ${pct(f.follow_rate, 2)}`} />
            <KpiCard label="Profile / link taps" kpi={d.kpis.profile_link_taps} format={(v) => fmt(v)} note={`link CTR ${pct(f.link_ctr)}`} />
          </section>
          <section className="ig-formulas" aria-label="Calculated rates">
            {[
              ["Hook rate", pct(f.hook_rate), "100 − skip rate"],
              ["Watch ratio", pct(f.watch_ratio, 0), "avg watch ÷ length"],
              ["Views / viewer", f.views_per_viewer ?? "—", "views ÷ reach"],
              ["ERR", pct(f.err), "interactions ÷ reach"],
              ["Share rate", pct(f.share_rate), "(shares + reposts) ÷ views"],
              ["Save rate", pct(f.save_rate), "saves ÷ reach"],
              ["Follow rate", pct(f.follow_rate, 2), "follows ÷ reach"],
              ["Link CTR", pct(f.link_ctr), "clicks ÷ profile visits"],
            ].map(([name, value, formula]) => (
              <div key={String(name)} title={String(formula)}>
                <span>{name}</span>
                <strong>{value}</strong>
                <small>{formula}</small>
              </div>
            ))}
          </section>

          <h2 className="ig-row-title">2 · Hook & retention</h2>
          <div className="ig-grid-2">
            <Panel title="Views vs reach over time" note={d.series[0]?.source === "account" ? "account daily" : "by reel publish day"} empty={!d.series.length}>
              <ResponsiveContainer width="100%" height={260}>
                <LineChart data={d.series} margin={{ top: 6, right: 12, left: -8, bottom: 0 }}>
                  <CartesianGrid stroke={C.grid} vertical={false} />
                  <XAxis dataKey="day" tick={{ fontSize: 11 }} tickFormatter={(v) => String(v).slice(5)} />
                  <YAxis tick={{ fontSize: 11 }} tickFormatter={(v) => fmt(Number(v))} />
                  <Tooltip formatter={(v) => fmt(Number(v))} />
                  <Legend />
                  <Line type="monotone" dataKey="views" name="Views" stroke={C.coral} strokeWidth={2.5} dot={false} />
                  <Line type="monotone" dataKey="reach" name="Reach" stroke={C.ink} strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </Panel>
            <Panel title="Skip rate vs avg watch time" note="high skip = weak 3-second hook" empty={!d.retention.some((r) => r.skip_rate !== null || r.avg_watch_s !== null)}>
              <ResponsiveContainer width="100%" height={260}>
                <ComposedChart data={d.retention} margin={{ top: 6, right: 12, left: -8, bottom: 0 }}>
                  <CartesianGrid stroke={C.grid} vertical={false} />
                  <XAxis dataKey="title" tick={{ fontSize: 10 }} interval={0} angle={-15} height={50} textAnchor="end" />
                  <YAxis yAxisId="pct" domain={[0, 100]} tick={{ fontSize: 11 }} tickFormatter={(v) => `${v}%`} />
                  <YAxis yAxisId="sec" orientation="right" tick={{ fontSize: 11 }} tickFormatter={(v) => `${v}s`} />
                  <Tooltip />
                  <Legend />
                  <Bar yAxisId="pct" dataKey="skip_rate" name="Skip rate %" fill={C.yellow} />
                  <Line yAxisId="sec" type="monotone" dataKey="avg_watch_s" name="Avg watch (s)" stroke={C.blue} strokeWidth={2.5} />
                </ComposedChart>
              </ResponsiveContainer>
            </Panel>
          </div>

          <h2 className="ig-row-title">3 · Engagement & virality</h2>
          <div className="ig-grid-2">
            <Panel title="Interactions by type" note={`${fmt(interactionsTotal)} total`} empty={!d.interactions_by_reel.length}>
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={d.interactions_by_reel} margin={{ top: 6, right: 12, left: -8, bottom: 0 }}>
                  <CartesianGrid stroke={C.grid} vertical={false} />
                  <XAxis dataKey="title" tick={{ fontSize: 10 }} interval={0} angle={-15} height={50} textAnchor="end" />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="likes" name="Likes" stackId="i" fill={C.coral} />
                  <Bar dataKey="comments" name="Comments" stackId="i" fill={C.ink} />
                  <Bar dataKey="saved" name="Saves" stackId="i" fill={C.green} />
                  <Bar dataKey="shares" name="Shares" stackId="i" fill={C.blue} />
                  <Bar dataKey="reposts" name="Reposts" stackId="i" fill={C.purple} />
                </BarChart>
              </ResponsiveContainer>
            </Panel>
            <Panel title={breakdown === "pillar" ? "Top content pillars" : "Performance by length"} empty={!d.breakdown[breakdown].length}>
              <div className="ig-toggle" role="tablist">
                <button type="button" role="tab" aria-selected={breakdown === "pillar"} onClick={() => setBreakdown("pillar")}>Pillars</button>
                <button type="button" role="tab" aria-selected={breakdown === "length"} onClick={() => setBreakdown("length")}>Lengths</button>
              </div>
              <ResponsiveContainer width="100%" height={230}>
                <BarChart data={d.breakdown[breakdown]} layout="vertical" margin={{ top: 4, right: 16, left: 8, bottom: 0 }}>
                  <CartesianGrid stroke={C.grid} horizontal={false} />
                  <XAxis type="number" tick={{ fontSize: 11 }} tickFormatter={(v) => fmt(Number(v))} />
                  <YAxis type="category" dataKey="name" width={100} tick={{ fontSize: 11 }} />
                  <Tooltip formatter={(v, n) => (n === "ERR %" ? pct(Number(v)) : fmt(Number(v)))} />
                  <Legend />
                  <Bar dataKey="avg_views" name="Avg views" fill={C.coral} />
                  <Bar dataKey="err" name="ERR %" fill={C.ink} />
                </BarChart>
              </ResponsiveContainer>
            </Panel>
          </div>

          <h2 className="ig-row-title">4 · Business & conversion funnel</h2>
          <Panel title="Views → profile → link → leads" note="leads are entered per reel in the table below">
            <Funnel stages={d.funnel} />
          </Panel>

          <h2 className="ig-row-title">5 · Reel-by-reel performance</h2>
          <Panel title="Every reel" note="click a header to sort · pillar, hook, length and leads are editable">
            <ReelTable rows={d.reels} onTag={(id, patch) => tag.mutate({ id, patch })} />
          </Panel>

          <section className="ig-cheats" aria-label="How to read it">
            <h2 className="ig-row-title">How to read it</h2>
            <div>
              <p><b>Skip rate &gt; 50%</b> → the first 3 seconds aren’t stopping the scroll. Rework the opening visual or text.</p>
              <p><b>Low skip, low watch ratio</b> → strong hook, but the middle drags or doesn’t deliver the promise.</p>
              <p><b>High views, low follow rate</b> → entertaining, but positioning or the call to action is unclear.</p>
              <p><b>High saves & shares, low link CTR</b> → great value; the bio/offer funnel needs a clearer next step.</p>
            </div>
          </section>
        </main>
      ) : null}
    </div>
  );
}
