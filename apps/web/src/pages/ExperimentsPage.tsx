import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ExternalLink, FlaskConical, Link2, Loader2, Split, Trophy, X } from "lucide-react";
import { type FormEvent, useState } from "react";
import { PageHeader } from "../components/PageHeader";
import { useDesk } from "../DeskContext";
import { instaApi } from "../insta";
import { reelsApi } from "../reels";

const API_URL = (import.meta.env.VITE_API_URL || "/api").replace(/\/$/, "");

interface Arm {
  reel: { id: string; status: string; title: string; hook: string; caption: string; image_prompt: string; video_prompt: string; ig_permalink: string; error: string } | null;
  media_id: string;
  permalink: string;
  successes: number | null;
  trials: number;
  unit: string;
  rate: number | null;
}

interface Experiment {
  id: string;
  created_at: string;
  name: string;
  hypothesis: string;
  variable: string;
  metric: string;
  status: "draft" | "running" | "concluded" | "discarded";
  winner: string;
  notes: string;
  results: {
    metric_label: string;
    arms: { a: Arm; b: Arm };
    state: string;
    verdict: string;
    p_value: number | null;
    lift: number | null;
    diff_pp: number | null;
    ci95_pp: [number, number] | null;
    needed_per_arm: number | null;
    more_needed: number | null;
  };
}

interface ExperimentList {
  experiments: Experiment[];
  variables: Record<string, string>;
  metrics: Record<string, string>;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, { credentials: "same-origin", headers: { "Content-Type": "application/json" }, ...init });
  if (!response.ok) {
    let message = `Request failed with ${response.status}`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") message = body.detail;
    } catch {
      /* non-JSON */
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

const expApi = {
  list: () => call<ExperimentList>("/experiments"),
  create: (body: Record<string, string>) => call<Experiment>("/experiments", { method: "POST", body: JSON.stringify(body) }),
  link: (body: Record<string, string>) => call<Experiment>("/experiments/link", { method: "POST", body: JSON.stringify(body) }),
  action: (id: string, action: "approve" | "discard") => call<Experiment>(`/experiments/${id}/${action}`, { method: "POST" }),
  conclude: (id: string, winner: string) => call<Experiment>(`/experiments/${id}/conclude`, { method: "POST", body: JSON.stringify({ winner }) }),
};

const fmtPct = (v: number | null | undefined, d = 1) => (v === null || v === undefined ? "—" : `${v.toFixed(d)}%`);

function ArmCard({ label, arm, best, variable }: { label: "A" | "B"; arm: Arm; best: boolean; variable: string }) {
  const changed =
    variable === "caption" ? arm.reel?.caption : variable === "visual" ? arm.reel?.image_prompt : arm.reel?.hook;
  return (
    <div className={`ab-arm clay ${best ? "is-best" : ""}`}>
      <div className="ab-arm-head">
        <span className={`ab-tag ab-tag-${label.toLowerCase()}`}>{label}</span>
        {best ? <Trophy size={16} aria-label="Leading" /> : null}
        {arm.permalink ? <a href={arm.permalink} target="_blank" rel="noreferrer" aria-label={`Open variant ${label}`}><ExternalLink size={14} /></a> : null}
      </div>
      <p className="ab-arm-title">{arm.reel?.title ?? (arm.media_id ? `Post ${arm.media_id}` : "—")}</p>
      {changed ? <p className="ab-arm-change">“{changed}”</p> : null}
      <div className="ab-rate">
        <strong>{fmtPct(arm.rate)}</strong>
        <span>{arm.successes === null ? "no data yet" : `${Math.round(arm.successes)} / ${arm.trials} ${arm.unit}`}</span>
      </div>
      <div className="ab-bar"><span style={{ width: `${Math.min(100, arm.rate ?? 0)}%` }} /></div>
      {arm.reel ? <small className="ab-status">Reel: {arm.reel.status}{arm.reel.error ? ` · ${arm.reel.error}` : ""}</small> : null}
    </div>
  );
}

function ExperimentCard({ exp, onAction, busy }: { exp: Experiment; onAction: (kind: string, value?: string) => void; busy: boolean }) {
  const r = exp.results;
  const best = r.arms.a.rate !== null && r.arms.b.rate !== null ? (r.arms.b.rate > r.arms.a.rate ? "b" : r.arms.a.rate > r.arms.b.rate ? "a" : "") : "";
  const stateClass = r.state.startsWith("winner") ? "is-win" : r.state === "no_difference" ? "is-tie" : "is-wait";
  return (
    <article className="ab-card glass">
      <header className="ab-card-head">
        <div>
          <p className="eyebrow">{exp.variable} test · {r.metric_label}</p>
          <h3>{exp.name}</h3>
          {exp.hypothesis ? <p className="ab-hypo">Hypothesis: {exp.hypothesis}</p> : null}
        </div>
        <span className={`ab-status-pill ab-${exp.status}`}>{exp.status}{exp.winner ? ` · winner ${exp.winner.toUpperCase()}` : ""}</span>
      </header>

      <div className="ab-arms">
        <ArmCard label="A" arm={r.arms.a} best={best === "a"} variable={exp.variable} />
        <div className="ab-vs">vs</div>
        <ArmCard label="B" arm={r.arms.b} best={best === "b"} variable={exp.variable} />
      </div>

      <div className={`ab-verdict ${stateClass}`}>{r.verdict}</div>
      <dl className="ab-stats">
        <div><dt>p-value</dt><dd>{r.p_value === null ? "—" : r.p_value < 0.001 ? "< 0.001" : r.p_value.toFixed(3)}</dd></div>
        <div><dt>Difference</dt><dd>{r.diff_pp === null ? "—" : `${r.diff_pp >= 0 ? "+" : ""}${r.diff_pp.toFixed(2)} pp`}</dd></div>
        <div><dt>95% CI</dt><dd>{r.ci95_pp ? `${r.ci95_pp[0].toFixed(1)} to ${r.ci95_pp[1].toFixed(1)} pp` : "—"}</dd></div>
        <div><dt>Relative lift</dt><dd>{r.lift === null ? "—" : `${(r.lift * 100).toFixed(1)}%`}</dd></div>
        <div><dt>Needed / variant</dt><dd>{r.needed_per_arm ?? "—"}{r.more_needed ? <small> ({r.more_needed} more)</small> : null}</dd></div>
      </dl>

      <footer className="ab-actions">
        {exp.status === "draft" ? (
          <>
            <button type="button" className="clay-button clay-button-sm" disabled={busy} onClick={() => onAction("approve")}>
              <Check size={15} /> Yes, make both reels
            </button>
            <button type="button" className="clay-ghost" disabled={busy} onClick={() => onAction("discard")}><X size={15} /> Discard</button>
            <small>Uses Higgsfield credits for two reels.</small>
          </>
        ) : null}
        {exp.status === "running" ? (
          <>
            <span className="ab-conclude-label">Conclude:</span>
            {["a", "b", "tie"].map((w) => (
              <button key={w} type="button" className="clay-ghost" disabled={busy} onClick={() => onAction("conclude", w)}>
                {w === "tie" ? "Tie" : `${w.toUpperCase()} wins`}
              </button>
            ))}
          </>
        ) : null}
      </footer>
    </article>
  );
}

export function ExperimentsPage() {
  const { notify } = useDesk();
  const queryClient = useQueryClient();
  const list = useQuery({ queryKey: ["experiments"], queryFn: expApi.list, refetchInterval: 30_000 });
  const reels = useQuery({ queryKey: ["reels"], queryFn: reelsApi.list });
  const posts = useQuery({ queryKey: ["insta", 365, "all", "all"], queryFn: () => instaApi.dashboard(365, "all", "all") });
  const [form, setForm] = useState({ reel_id: "", variable: "hook", metric: "hook_rate", hypothesis: "" });
  const [linkForm, setLinkForm] = useState({ name: "", media_a: "", media_b: "", variable: "hook", metric: "hook_rate" });
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["experiments"] });
    void queryClient.invalidateQueries({ queryKey: ["reels"] });
  };
  const onError = (e: Error) => notify(e.message, "error");

  const create = useMutation({ mutationFn: () => expApi.create(form), onSuccess: () => { notify("Variant B written by Muse. Review it, then approve.", "success"); refresh(); }, onError });
  const link = useMutation({ mutationFn: () => expApi.link(linkForm), onSuccess: () => { notify("Test linked", "success"); refresh(); }, onError });
  const act = useMutation({
    mutationFn: ({ id, kind, value }: { id: string; kind: string; value?: string }) =>
      kind === "conclude" ? expApi.conclude(id, value ?? "tie") : expApi.action(id, kind as "approve" | "discard"),
    onSuccess: refresh,
    onError,
  });

  const inTest = new Set((list.data?.experiments ?? []).flatMap((e) => [e.results.arms.a.reel?.id, e.results.arms.b.reel?.id]));
  const ideas = (reels.data ?? []).filter((r) => r.status === "suggested" && !inTest.has(r.id));
  const media = posts.data?.reels ?? [];
  const metrics = list.data?.metrics ?? {};
  const variables = list.data?.variables ?? {};

  return (
    <div className="page-stack">
      <PageHeader
        eyebrow="Experiments"
        title="A/B tests"
        description="Change one thing, keep everything else identical, and let a two-proportion z-test decide. Results are only called with enough data and p < 0.05."
      />

      <div className="ab-forms">
        <form className="glass ab-form" onSubmit={(e: FormEvent) => { e.preventDefault(); create.mutate(); }}>
          <h3><FlaskConical size={18} /> New test from an idea</h3>
          <label>Idea (variant A)
            <select required value={form.reel_id} onChange={(e) => setForm({ ...form, reel_id: e.target.value })}>
              <option value="">Choose an idea waiting for your yes…</option>
              {ideas.map((r) => <option key={r.id} value={r.id}>{r.title}</option>)}
            </select>
          </label>
          <div className="ab-form-row">
            <label>Change only
              <select value={form.variable} onChange={(e) => setForm({ ...form, variable: e.target.value })}>
                {Object.keys(variables).map((v) => <option key={v} value={v}>{v}</option>)}
              </select>
            </label>
            <label>Decide by
              <select value={form.metric} onChange={(e) => setForm({ ...form, metric: e.target.value })}>
                {Object.entries(metrics).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </label>
          </div>
          <label>Hypothesis (optional)
            <input value={form.hypothesis} maxLength={400} placeholder="A question hook will hold more viewers past 3 seconds"
              onChange={(e) => setForm({ ...form, hypothesis: e.target.value })} />
          </label>
          <button type="submit" className="clay-button" disabled={create.isPending || !form.reel_id}>
            {create.isPending ? <Loader2 size={16} className="spin" /> : <Split size={16} />} Write variant B
          </button>
          {!ideas.length ? <small>No ideas waiting. Get fresh ideas on the Reels page first.</small> : null}
        </form>

        <form className="glass ab-form" onSubmit={(e: FormEvent) => { e.preventDefault(); link.mutate(); }}>
          <h3><Link2 size={18} /> Compare two published posts</h3>
          <label>Name
            <input required minLength={2} value={linkForm.name} onChange={(e) => setLinkForm({ ...linkForm, name: e.target.value })} placeholder="Question vs claim hook" />
          </label>
          <div className="ab-form-row">
            {(["media_a", "media_b"] as const).map((key, i) => (
              <label key={key}>Variant {i ? "B" : "A"}
                <select required value={linkForm[key]} onChange={(e) => setLinkForm({ ...linkForm, [key]: e.target.value })}>
                  <option value="">Choose a post…</option>
                  {media.map((m) => <option key={m.media_id} value={m.media_id}>{m.title.slice(0, 50)}</option>)}
                </select>
              </label>
            ))}
          </div>
          <label>Decide by
            <select value={linkForm.metric} onChange={(e) => setLinkForm({ ...linkForm, metric: e.target.value })}>
              {Object.entries(metrics).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <button type="submit" className="clay-button" disabled={link.isPending || !linkForm.media_a || !linkForm.media_b}>
            {link.isPending ? <Loader2 size={16} className="spin" /> : <Link2 size={16} />} Start comparison
          </button>
        </form>
      </div>

      {list.isLoading ? <p className="empty-state compact">Loading…</p> : null}
      {list.isError ? <p className="reels-alert">{(list.error as Error).message}</p> : null}
      <section className="ab-list">
        {(list.data?.experiments ?? []).filter((e) => e.status !== "discarded").map((exp) => (
          <ExperimentCard key={exp.id} exp={exp} busy={act.isPending && act.variables?.id === exp.id}
            onAction={(kind, value) => act.mutate({ id: exp.id, kind, value })} />
        ))}
        {list.data && !list.data.experiments.some((e) => e.status !== "discarded") ? (
          <p className="empty-state compact">No tests yet. Start one above.</p>
        ) : null}
      </section>

      <section className="glass ab-guide">
        <h3>Reading a test honestly</h3>
        <ul>
          <li>Each variant needs at least 100 trials (views or reach) before a result is called; small reels stay “collecting”.</li>
          <li>A winner needs p &lt; 0.05. The 95% interval shows the plausible size of the difference, not just its direction.</li>
          <li>Instagram shows each reel to different people at different times, so repeat a winning change before making it your default.</li>
        </ul>
      </section>
    </div>
  );
}
