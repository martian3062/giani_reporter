import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Check,
  ChevronDown,
  ExternalLink,
  Lightbulb,
  Link2,
  Loader2,
  RotateCcw,
  Send,
  Sparkles,
  TrendingUp,
  X,
} from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { PageHeader } from "../components/PageHeader";
import { useDesk } from "../DeskContext";
import {
  ACTIVE,
  type Dashboard,
  type Reel,
  reelsApi,
  STAGE_LABEL,
  STAGE_PROGRESS,
  usd,
} from "../reels";

function Meter({ label, used, limit, unit, hint }: { label: string; used: number; limit: number; unit: string; hint?: string }) {
  const percent = limit > 0 ? Math.min(100, (used / limit) * 100) : 0;
  const tone = percent >= 100 ? "full" : percent >= 75 ? "warn" : "ok";
  return (
    <div className={`reels-meter reels-meter-${tone}`}>
      <div className="reels-meter-top">
        <span>{label}</span>
        <strong>
          {unit === "$" ? `${usd(used)} / ${usd(limit)}` : `${used.toFixed(used % 1 ? 1 : 0)} / ${limit} ${unit}`}
        </strong>
      </div>
      <div className="reels-meter-track" role="progressbar" aria-valuenow={Math.round(percent)} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
        <span style={{ width: `${percent}%` }} />
      </div>
      {hint ? <small>{hint}</small> : null}
    </div>
  );
}

function Readiness({ dash }: { dash: Dashboard }) {
  const r = dash.readiness;
  const items: { ok: boolean; label: string; fix: string }[] = [
    { ok: r.muse, label: "Muse reasoning", fix: "MUSE_API_KEY" },
    { ok: r.higgsfield, label: "Higgsfield video", fix: "Connect Higgsfield (below)" },
    { ok: r.instagram, label: "Instagram account", fix: "INSTAGRAM_USER_ID + ACCESS_TOKEN" },
    { ok: r.instagram_publish_enabled, label: "Auto-posting", fix: "INSTAGRAM_PUBLISH_ENABLED=true" },
    { ok: r.dashboard_password, label: "Dashboard login", fix: "DASHBOARD_PASSWORD" },
  ];
  const missing = items.filter((item) => !item.ok);
  return (
    <section className="reels-readiness" aria-label="Connections">
      {items.map((item) => (
        <span key={item.label} className={`reels-pill ${item.ok ? "is-ok" : "is-missing"}`} title={item.ok ? "Connected" : `Set ${item.fix}`}>
          {item.ok ? <Check size={13} /> : <X size={13} />}
          {item.label}
        </span>
      ))}
      {missing.length ? (
        <p className="reels-readiness-note">
          Still to connect: {missing.map((item) => item.fix).join(", ")}. Ideas still work; those steps wait until the key is set.
        </p>
      ) : null}
    </section>
  );
}

function HiggsfieldPanel() {
  const { notify } = useDesk();
  const queryClient = useQueryClient();
  const status = useQuery({ queryKey: ["higgsfield"], queryFn: reelsApi.higgsfieldStatus, refetchInterval: 120_000 });
  const connect = useMutation({
    mutationFn: reelsApi.higgsfieldConnect,
    onSuccess: ({ authorize_url }) => window.location.assign(authorize_url),
    onError: (e: Error) => notify(e.message, "error"),
  });
  const disconnect = useMutation({
    mutationFn: reelsApi.higgsfieldDisconnect,
    onSuccess: () => {
      notify("Signed out of Higgsfield", "info");
      void queryClient.invalidateQueries({ queryKey: ["higgsfield"] });
      void queryClient.invalidateQueries({ queryKey: ["reels-dashboard"] });
    },
  });
  const hf = status.data;
  const needsSignIn = !hf?.connected || hf?.needs_reconnect;
  return (
    <section className={`panel reels-hf ${needsSignIn ? "is-off" : "is-on"}`} aria-label="Higgsfield connection">
      <div className="reels-hf-copy">
        <p className="eyebrow">Higgsfield · your subscription</p>
        {needsSignIn ? (
          <p>
            <strong>Not connected.</strong> Sign in with your Higgsfield account; reels use your plan’s credits
            through Higgsfield’s official connector. No API key needed.
          </p>
        ) : (
          <p>
            <strong>Connected</strong>
            {hf?.plan ? ` · ${hf.plan} plan` : ""}
            {typeof hf?.credits === "number" ? ` · ${hf.credits} credits left` : ""} · model{" "}
            <code>{hf?.model}</code>
          </p>
        )}
        {hf?.error ? <p className="reels-wait">{hf.error}</p> : null}
      </div>
      {needsSignIn ? (
        <button type="button" className="button button-primary" onClick={() => connect.mutate()} disabled={connect.isPending}>
          {connect.isPending ? <Loader2 size={16} className="spin" /> : <Link2 size={16} />}
          Connect Higgsfield
        </button>
      ) : (
        <button type="button" className="button button-ghost button-compact" onClick={() => disconnect.mutate()} disabled={disconnect.isPending}>
          Disconnect
        </button>
      )}
    </section>
  );
}

function SuggestionCard({ reel, onApprove, onReject, busy }: { reel: Reel; onApprove: () => void; onReject: () => void; busy: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <article className="reels-card">
      <header className="reels-card-head">
        <div>
          <p className="eyebrow">
            {reel.origin === "prompt" ? "Your prompt" : "Trend pick"}
            {reel.reasoning_source === "fallback" ? " · basic idea (AI unavailable)" : ""}
          </p>
          <h3>{reel.title}</h3>
        </div>
        {reel.score > 0 ? (
          <span className="reels-score" title="AI-predicted engagement, 1-10">
            {reel.score.toFixed(0)}
            <small>/10</small>
          </span>
        ) : null}
      </header>
      {reel.hook ? <p className="reels-hook">“{reel.hook}”</p> : null}
      {reel.trend_reference ? (
        <p className="reels-trend">
          <TrendingUp size={14} /> {reel.trend_reference}
        </p>
      ) : null}
      {reel.concept ? <p className="reels-concept">{reel.concept}</p> : null}
      <div className="reels-caption">
        <span className="reels-label">Caption</span>
        <p>{reel.caption}</p>
        {reel.hashtags.length ? <p className="reels-tags">{reel.hashtags.map((tag) => `#${tag}`).join(" ")}</p> : null}
      </div>
      <button type="button" className="reels-disclosure" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
        <ChevronDown size={15} className={open ? "is-open" : ""} /> What the video will show
      </button>
      {open ? (
        <dl className="reels-prompts">
          <dt>Opening frame (9:16)</dt>
          <dd>{reel.image_prompt || "—"}</dd>
          <dt>Motion (5 s)</dt>
          <dd>{reel.video_prompt || "—"}</dd>
        </dl>
      ) : null}
      <footer className="reels-card-actions">
        <button type="button" className="button button-primary" onClick={onApprove} disabled={busy}>
          {busy ? <Loader2 size={16} className="spin" /> : <Check size={16} />}
          Yes, make this reel
        </button>
        <button type="button" className="button button-ghost" onClick={onReject} disabled={busy}>
          Skip
        </button>
      </footer>
    </article>
  );
}

function ProductionRow({ reel, onRetry, onCancel, busy }: { reel: Reel; onRetry: () => void; onCancel: () => void; busy: boolean }) {
  const progress = STAGE_PROGRESS[reel.status] ?? 0;
  const waiting = Boolean(reel.error) && reel.status !== "failed";
  return (
    <li className={`reels-row reels-row-${reel.status}`}>
      <div className="reels-row-main">
        <strong>{reel.title}</strong>
        <span className="reels-stage">{STAGE_LABEL[reel.status]}</span>
        {reel.status !== "failed" ? (
          <div className="reels-progress" aria-hidden="true">
            <span style={{ width: `${progress}%` }} className={waiting ? "is-waiting" : ""} />
          </div>
        ) : null}
        {reel.error ? <p className={reel.status === "failed" ? "reels-error" : "reels-wait"}>{reel.error}</p> : null}
      </div>
      <div className="reels-row-side">
        {reel.estimated_credits ? <span className="reels-cost">{reel.estimated_credits} credits</span> : null}
        {reel.status === "failed" ? (
          <button type="button" className="button button-secondary button-compact" onClick={onRetry} disabled={busy}>
            <RotateCcw size={14} /> Retry
          </button>
        ) : null}
        {reel.video_url ? (
          <a className="text-link" href={reel.video_url} target="_blank" rel="noreferrer">
            Watch video <ExternalLink size={14} />
          </a>
        ) : null}
        {reel.status === "approved" ? (
          <button type="button" className="button button-ghost button-compact" onClick={onCancel} disabled={busy} title="Nothing has been generated yet, so no credits are spent">
            <X size={14} /> Cancel
          </button>
        ) : null}
      </div>
    </li>
  );
}

export function ReelsPage() {
  const { notify } = useDesk();
  const queryClient = useQueryClient();
  const [prompt, setPrompt] = useState("");
  const [search, setSearch] = useSearchParams();

  useEffect(() => {
    const result = search.get("higgsfield");
    if (!result) return;
    if (result === "connected") notify("Higgsfield connected. Approved reels start now.", "success");
    else notify(`Higgsfield sign-in failed: ${search.get("reason") ?? "unknown reason"}`, "error");
    setSearch({}, { replace: true });
  }, [search, setSearch, notify]);

  const dashboard = useQuery({
    queryKey: ["reels-dashboard"],
    queryFn: reelsApi.dashboard,
    refetchInterval: (query) => ((query.state.data?.active ?? 0) > 0 ? 5_000 : 30_000),
  });
  const reels = useQuery({
    queryKey: ["reels"],
    queryFn: reelsApi.list,
    refetchInterval: () => ((dashboard.data?.active ?? 0) > 0 ? 5_000 : 30_000),
  });

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["reels"] });
    void queryClient.invalidateQueries({ queryKey: ["reels-dashboard"] });
  };
  const onError = (error: Error) => notify(error.message, "error");

  const suggest = useMutation({
    mutationFn: reelsApi.suggest,
    onSuccess: (result) => {
      notify(
        result.source === "muse"
          ? `${result.created.length} new reel ideas from today's trends`
          : `Basic ideas created. AI unavailable: ${result.warning}`,
        result.source === "muse" ? "success" : "info",
      );
      refresh();
    },
    onError,
  });
  const fromPrompt = useMutation({
    mutationFn: reelsApi.prompt,
    onSuccess: () => {
      setPrompt("");
      notify("Idea ready for your yes below", "success");
      refresh();
    },
    onError,
  });
  const decide = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "approve" | "reject" | "retry" | "cancel" }) => reelsApi[action](id),
    onSuccess: (_reel, { action }) => {
      if (action === "approve") notify("Approved. Making the reel and posting it automatically.", "success");
      refresh();
    },
    onError,
  });

  const all = reels.data ?? [];
  const queue = all.filter((reel) => reel.status === "suggested").sort((a, b) => b.score - a.score);
  const production = all.filter((reel) => ACTIVE.includes(reel.status) || reel.status === "failed");
  const published = all.filter((reel) => reel.status === "published").slice(0, 8);
  const dash = dashboard.data;
  const authProblem = dashboard.error && "status" in dashboard.error ? (dashboard.error as { status: number }).status : 0;

  return (
    <div className="page-stack reels-page">
      <PageHeader
        eyebrow="Reels autopilot"
        title="Say yes. The rest is automatic."
        description="AI reads today's trends and your past results, then suggests reels. One yes generates the video with Higgsfield and posts it to Instagram."
        action={
          <button type="button" className="button button-primary" onClick={() => suggest.mutate()} disabled={suggest.isPending}>
            {suggest.isPending ? <Loader2 size={16} className="spin" /> : <Sparkles size={16} />}
            Get fresh ideas
          </button>
        }
      />

      {dashboard.isError ? (
        <div className="reels-alert" role="alert">
          {authProblem === 503
            ? "The server is locked until DASHBOARD_PASSWORD is set."
            : `Cannot reach the reels service: ${dashboard.error.message}`}
        </div>
      ) : null}

      {dash ? (
        <>
          <Readiness dash={dash} />
          <HiggsfieldPanel />
          <section className="reels-meters" aria-label="Budgets">
            <Meter
              label="Higgsfield today"
              used={dash.budgets.higgsfield.credits_used_today}
              limit={dash.budgets.higgsfield.credit_limit}
              unit="credits"
              hint={`${dash.budgets.higgsfield.model} · ${dash.budgets.higgsfield.duration}s 9:16. Resets at midnight IST; reels past the cap wait for tomorrow.`}
            />
            <Meter
              label="Higgsfield this month"
              used={dash.budgets.higgsfield.credits_used_month ?? 0}
              limit={dash.budgets.higgsfield.monthly_credit_limit ?? 0}
              unit="credits"
              hint="Hard monthly cap. Reels past it wait for next month."
            />
            <Meter
              label="AI reasoning this month"
              used={dash.budgets.reasoning.usd_used_month}
              limit={dash.budgets.reasoning.usd_limit}
              unit="$"
              hint={dash.budgets.reasoning.model}
            />
            <Meter
              label="Posts today"
              used={dash.published_today}
              limit={dash.daily_post_limit}
              unit="reels"
              hint="Instagram daily limit set for this account"
            />
          </section>
        </>
      ) : null}

      <section className="panel reels-prompt">
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (prompt.trim().length >= 3) fromPrompt.mutate(prompt.trim());
          }}
        >
          <label htmlFor="reel-prompt" className="reels-label">
            <Lightbulb size={14} /> Have an idea? Describe it and AI turns it into a reel plan
          </label>
          <div className="reels-prompt-row">
            <textarea
              id="reel-prompt"
              rows={2}
              maxLength={600}
              placeholder="e.g. A 5-second reel on why everyone is talking about AI agents this week"
              value={prompt}
              onChange={(event) => setPrompt(event.target.value)}
            />
            <button type="submit" className="button button-secondary" disabled={fromPrompt.isPending || prompt.trim().length < 3}>
              {fromPrompt.isPending ? <Loader2 size={16} className="spin" /> : <Send size={16} />}
              Create idea
            </button>
          </div>
        </form>
      </section>

      <section aria-labelledby="queue-heading">
        <div className="section-heading">
          <h2 id="queue-heading">Waiting for your yes</h2>
          <p>{queue.length ? `${queue.length} idea${queue.length > 1 ? "s" : ""}, best first` : ""}</p>
        </div>
        {reels.isLoading ? (
          <div className="empty-state compact">Loading…</div>
        ) : queue.length ? (
          <div className="reels-grid">
            {queue.map((reel) => (
              <SuggestionCard
                key={reel.id}
                reel={reel}
                busy={decide.isPending && decide.variables?.id === reel.id}
                onApprove={() => decide.mutate({ id: reel.id, action: "approve" })}
                onReject={() => decide.mutate({ id: reel.id, action: "reject" })}
              />
            ))}
          </div>
        ) : (
          <div className="empty-state compact">
            No ideas waiting. n8n adds fresh trend picks every morning, or press “Get fresh ideas”.
          </div>
        )}
      </section>

      {production.length ? (
        <section className="panel" aria-labelledby="production-heading">
          <div className="panel-header">
            <h2 id="production-heading">In production</h2>
            <span>updates every 5 seconds</span>
          </div>
          <ul className="reels-rows">
            {production.map((reel) => (
              <ProductionRow
                key={reel.id}
                reel={reel}
                busy={decide.isPending && decide.variables?.id === reel.id}
                onRetry={() => decide.mutate({ id: reel.id, action: "retry" })}
                onCancel={() => decide.mutate({ id: reel.id, action: "cancel" })}
              />
            ))}
          </ul>
        </section>
      ) : null}

      {published.length ? (
        <section className="panel" aria-labelledby="published-heading">
          <div className="panel-header">
            <h2 id="published-heading">Recently published</h2>
          </div>
          <ul className="reels-rows">
            {published.map((reel) => (
              <li key={reel.id} className="reels-row">
                <div className="reels-row-main">
                  <strong>{reel.title}</strong>
                  <span className="reels-stage">
                    {new Date(reel.published_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" })}
                  </span>
                </div>
                {reel.ig_permalink ? (
                  <a className="text-link" href={reel.ig_permalink} target="_blank" rel="noreferrer">
                    View on Instagram <ExternalLink size={14} />
                  </a>
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
