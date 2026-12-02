import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, Eye, Heart, Loader2, RefreshCw, Share2, Users } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { PageHeader } from "../components/PageHeader";
import { useDesk } from "../DeskContext";
import { useTheme } from "../theme";
import { compact, type MediaInsight, reelsApi, usd } from "../reels";

const PALETTE = {
  light: { INK: "#182334", CORAL: "#ff6246", BLUE: "#4d97bd", YELLOW: "#f2cf67", GRID: "#e4ddd0" },
  dark: { INK: "#ececf0", CORAL: "#ff7a5f", BLUE: "#6fb0d8", YELLOW: "#e6b73c", GRID: "#2a2a31" },
};

type SortKey = "posted_at" | "views" | "reach" | "likes" | "shares" | "saved";

function Kpi({ icon: Icon, label, value, note, tone }: { icon: typeof Eye; label: string; value: string; note: string; tone?: string }) {
  return (
    <article className={`stat-card ${tone === "dark" ? "stat-dark" : ""}`}>
      <span className={`stat-icon ${tone && tone !== "dark" ? `accent-${tone}` : ""}`}>
        <Icon size={20} />
      </span>
      <p>{label}</p>
      <strong>{value}</strong>
      <small>{note}</small>
    </article>
  );
}

function ChartPanel({ title, note, children, empty }: { title: string; note?: string; children: ReactNode; empty: boolean }) {
  return (
    <article className="panel reels-chart">
      <div className="panel-header">
        <h2>{title}</h2>
        {note ? <span>{note}</span> : null}
      </div>
      <div className="reels-chart-body">
        {empty ? <div className="empty-state compact">No data yet. Press “Sync Instagram”.</div> : children}
      </div>
    </article>
  );
}

const shortDay = (day: string) =>
  new Date(`${day}T00:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short" });

export function AnalyticsPage() {
  const { notify } = useDesk();
  const [theme] = useTheme();
  const { INK, CORAL, BLUE, YELLOW, GRID } = PALETTE[theme];
  const queryClient = useQueryClient();
  const [sort, setSort] = useState<SortKey>("posted_at");
  const { data, isLoading, error } = useQuery({ queryKey: ["reels-dashboard"], queryFn: reelsApi.dashboard, refetchInterval: 60_000 });

  const sync = useMutation({
    mutationFn: reelsApi.syncAnalytics,
    onSuccess: (result) => {
      if (!result.ok) notify(`Sync failed: ${result.error}`, "error");
      else if (result.warnings?.length) notify(`Synced ${result.synced} posts. ${result.warnings[0]}`, "info");
      else notify(`Synced ${result.synced} posts`, "success");
      void queryClient.invalidateQueries({ queryKey: ["reels-dashboard"] });
    },
    onError: (e: Error) => notify(e.message, "error"),
  });

  const analytics = data?.analytics;
  const posts = useMemo(() => {
    const rows = [...(analytics?.posts ?? [])];
    rows.sort((a, b) =>
      sort === "posted_at" ? b.posted_at.localeCompare(a.posted_at) : (b[sort] as number) - (a[sort] as number),
    );
    return rows;
  }, [analytics?.posts, sort]);

  const history = (analytics?.history ?? []).map((row) => ({ ...row, label: shortDay(row.local_day) }));
  const top = (analytics?.top_posts ?? []).map((post: MediaInsight, index) => ({
    name: `#${index + 1} ${(post.caption || "Untitled").split("\n")[0].slice(0, 28)}`,
    views: post.views,
    interactions: post.total_interactions,
  }));
  const spend = (data?.spend_by_day ?? []).map((row) => ({ ...row, label: shortDay(row.day) }));
  const totals = analytics?.totals;

  return (
    <div className="page-stack reels-page">
      <PageHeader
        eyebrow="Analytics"
        title="How the reels are doing"
        description="Instagram results for your latest 25 posts, follower growth, and what the AI and video generation are costing."
        action={
          <button type="button" className="button button-secondary" onClick={() => sync.mutate()} disabled={sync.isPending}>
            {sync.isPending ? <Loader2 size={16} className="spin" /> : <RefreshCw size={16} />}
            Sync Instagram
          </button>
        }
      />

      {error ? <div className="reels-alert" role="alert">Cannot load analytics: {(error as Error).message}</div> : null}
      {isLoading ? <div className="empty-state compact">Loading…</div> : null}

      {data && totals ? (
        <>
          <section className="stat-grid" aria-label="Key results">
            <Kpi icon={Users} label="Followers" value={compact(analytics.followers)} note="latest daily snapshot" tone="dark" />
            <Kpi icon={Eye} label="Views" value={compact(totals.views)} note={`reach ${compact(totals.reach)}`} tone="blue" />
            <Kpi icon={Heart} label="Interactions" value={compact(totals.total_interactions)} note={`${compact(totals.likes)} likes · ${compact(totals.comments)} comments`} tone="coral" />
            <Kpi icon={Activity} label="Engagement" value={`${analytics.engagement_rate.toFixed(1)}%`} note="interactions ÷ reach" tone="yellow" />
          </section>

          <section className="reels-chart-grid">
            <ChartPanel title="Followers and daily reach" note="last 30 days" empty={history.length === 0}>
              <ResponsiveContainer width="100%" height={260}>
                <AreaChart data={history} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                  <CartesianGrid stroke={GRID} vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                  <YAxis yAxisId="left" tick={{ fontSize: 11 }} tickFormatter={compact} />
                  <YAxis yAxisId="right" orientation="right" tick={{ fontSize: 11 }} tickFormatter={compact} />
                  <Tooltip formatter={(value) => compact(Number(value))} />
                  <Legend />
                  <Area yAxisId="left" type="monotone" dataKey="followers" name="Followers" stroke={INK} fill={INK} fillOpacity={0.08} strokeWidth={2} />
                  <Area yAxisId="right" type="monotone" dataKey="reach" name="Reach" stroke={CORAL} fill={CORAL} fillOpacity={0.12} strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            </ChartPanel>

            <ChartPanel title="Top reels by views" empty={top.length === 0}>
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={top} layout="vertical" margin={{ top: 4, right: 12, left: 8, bottom: 0 }}>
                  <CartesianGrid stroke={GRID} horizontal={false} />
                  <XAxis type="number" tick={{ fontSize: 11 }} tickFormatter={compact} />
                  <YAxis type="category" dataKey="name" width={150} tick={{ fontSize: 11 }} />
                  <Tooltip formatter={(value) => compact(Number(value))} />
                  <Bar dataKey="views" name="Views" fill={BLUE} radius={[0, 3, 3, 0]} />
                  <Bar dataKey="interactions" name="Interactions" fill={CORAL} radius={[0, 3, 3, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </ChartPanel>

            <ChartPanel title="Spend per day" note="Higgsfield credits · Muse dollars" empty={spend.length === 0}>
              <ResponsiveContainer width="100%" height={240}>
                <ComposedChart data={spend} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                  <CartesianGrid stroke={GRID} vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                  <YAxis yAxisId="credits" tick={{ fontSize: 11 }} />
                  <YAxis yAxisId="usd" orientation="right" tick={{ fontSize: 11 }} tickFormatter={(value) => `$${value}`} />
                  <Tooltip formatter={(value, name) => (name === "Muse ($)" ? usd(Number(value)) : `${Number(value)} credits`)} />
                  <Legend />
                  <Bar yAxisId="credits" dataKey="higgsfield_credits" name="Higgsfield credits" fill={YELLOW} />
                  <Line yAxisId="usd" type="monotone" dataKey="muse_usd" name="Muse ($)" stroke={INK} strokeWidth={2} dot={false} />
                </ComposedChart>
              </ResponsiveContainer>
            </ChartPanel>

            <article className="panel reels-budget-card">
              <div className="panel-header">
                <h2>Monthly budget</h2>
              </div>
              <dl>
                <dt>AI reasoning (Muse)</dt>
                <dd>{usd(data.budgets.reasoning.usd_used_month)} of {usd(data.budgets.reasoning.usd_limit)}</dd>
                <dt>Higgsfield today (your subscription)</dt>
                <dd>
                  {data.budgets.higgsfield.credits_used_today} of {data.budgets.higgsfield.credit_limit} credits
                  <small> · {data.budgets.higgsfield.model}</small>
                </dd>
                <dt>Hosting cap (Railway)</dt>
                <dd>
                  {usd(data.budgets.hosting.total_usd)} total · app {usd(data.budgets.hosting.app_usd)} · n8n {usd(data.budgets.hosting.n8n_usd)}
                </dd>
              </dl>
              <p className="muted-copy">Railway bills hosting directly; check real usage in Railway → Usage.</p>
            </article>
          </section>

          <section className="panel">
            <div className="panel-header">
              <h2>All posts</h2>
              <label className="reels-sort">
                Sort by{" "}
                <select value={sort} onChange={(event) => setSort(event.target.value as SortKey)}>
                  <option value="posted_at">Newest</option>
                  <option value="views">Views</option>
                  <option value="reach">Reach</option>
                  <option value="likes">Likes</option>
                  <option value="shares">Shares</option>
                  <option value="saved">Saves</option>
                </select>
              </label>
            </div>
            {posts.length ? (
              <div className="reels-table-wrap">
                <table className="reels-table">
                  <thead>
                    <tr>
                      <th scope="col">Post</th>
                      <th scope="col">Date</th>
                      <th scope="col">Views</th>
                      <th scope="col">Reach</th>
                      <th scope="col">Likes</th>
                      <th scope="col">Comments</th>
                      <th scope="col"><Share2 size={13} aria-label="Shares" /></th>
                      <th scope="col">Saves</th>
                    </tr>
                  </thead>
                  <tbody>
                    {posts.map((post) => (
                      <tr key={post.media_id}>
                        <td>
                          <a href={post.permalink} target="_blank" rel="noreferrer">
                            {(post.caption || "Untitled").split("\n")[0].slice(0, 60)}
                          </a>
                          {post.reel_id ? <span className="reels-badge">autopilot</span> : null}
                        </td>
                        <td>{post.posted_at ? new Date(post.posted_at).toLocaleDateString("en-IN", { day: "2-digit", month: "short" }) : "—"}</td>
                        <td>{compact(post.views)}</td>
                        <td>{compact(post.reach)}</td>
                        <td>{compact(post.likes)}</td>
                        <td>{compact(post.comments)}</td>
                        <td>{compact(post.shares)}</td>
                        <td>{compact(post.saved)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="empty-state compact">No posts synced yet.</div>
            )}
          </section>

          <section className="panel">
            <div className="panel-header">
              <h2>Automation log</h2>
              <span>n8n schedule and dashboard actions</span>
            </div>
            {data.runs.length ? (
              <ul className="reels-rows">
                {data.runs.map((run) => (
                  <li key={run.id} className="reels-row">
                    <div className="reels-row-main">
                      <strong>
                        <span className={`reels-dot ${run.ok ? "is-ok" : "is-bad"}`} /> {run.kind}
                      </strong>
                      <span className="reels-stage">{run.detail}</span>
                    </div>
                    <span className="reels-cost">
                      {new Date(run.created_at).toLocaleString("en-IN", { dateStyle: "short", timeStyle: "short" })}
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="empty-state compact">Nothing has run yet.</div>
            )}
          </section>
        </>
      ) : null}
    </div>
  );
}
