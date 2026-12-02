/** Reels autopilot: types and API calls (same-origin; the browser's sign-in is reused). */

const API_URL = (import.meta.env.VITE_API_URL || "/api").replace(/\/$/, "");

export type ReelStatus =
  | "suggested"
  | "approved"
  | "generating"
  | "generated"
  | "publishing"
  | "unclear"
  | "published"
  | "failed"
  | "rejected";

export interface Reel {
  id: string;
  created_at: string;
  updated_at: string;
  origin: "trend" | "prompt";
  status: ReelStatus;
  title: string;
  hook: string;
  concept: string;
  image_prompt: string;
  video_prompt: string;
  caption: string;
  hashtags: string[];
  trend_reference: string;
  score: number;
  user_prompt: string;
  reasoning_source: string;
  image_url: string;
  video_url: string;
  estimated_credits: number;
  credits_spent: number;
  ig_permalink: string;
  error: string;
  approved_at: string;
  published_at: string;
}

export interface MediaInsight {
  media_id: string;
  reel_id: string;
  media_type: string;
  caption: string;
  permalink: string;
  posted_at: string;
  views: number;
  reach: number;
  likes: number;
  comments: number;
  shares: number;
  saved: number;
  total_interactions: number;
}

export interface AccountSnapshot {
  local_day: string;
  followers: number;
  media_count: number;
  reach: number;
  views: number;
  profile_views: number;
}

export interface Dashboard {
  readiness: Record<
    "muse" | "higgsfield" | "instagram" | "instagram_publish_enabled" | "r2" | "dashboard_password" | "automation_key",
    boolean
  >;
  counts: Record<ReelStatus, number>;
  active: number;
  published_today: number;
  daily_post_limit: number;
  budgets: {
    higgsfield: {
      connected: boolean;
      credits_used_today: number;
      credit_limit: number;
      credits_used_month?: number;
      monthly_credit_limit?: number;
      model: string;
      duration: number;
    };
    reasoning: { usd_used_month: number; usd_limit: number; model: string };
    hosting: { total_usd: number; app_usd: number; n8n_usd: number };
  };
  analytics: {
    totals: Record<"views" | "reach" | "likes" | "comments" | "shares" | "saved" | "total_interactions", number>;
    engagement_rate: number;
    followers: number;
    history: AccountSnapshot[];
    top_posts: MediaInsight[];
    posts: MediaInsight[];
  };
  spend_by_day: { day: string; muse_usd: number; higgsfield_credits: number }[];
  runs: { id: string; created_at: string; kind: string; ok: boolean; detail: string }[];
}

export interface HiggsfieldStatus {
  connected: boolean;
  account: string;
  connected_at: string;
  model: string;
  daily_credit_limit: number;
  credits?: number;
  plan?: string;
  error?: string;
  needs_reconnect?: boolean;
}

export interface SuggestResult {
  created: Reel[];
  source: "muse" | "fallback";
  warning: string;
}

export class ReelsApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!response.ok) {
    let message = `Request failed with ${response.status}`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") message = body.detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ReelsApiError(message, response.status);
  }
  return (await response.json()) as T;
}

export const reelsApi = {
  dashboard: () => call<Dashboard>("/reels/dashboard"),
  list: () => call<Reel[]>("/reels?limit=100"),
  suggest: () => call<SuggestResult>("/reels/suggest", { method: "POST" }),
  prompt: (prompt: string) =>
    call<SuggestResult>("/reels/prompt", { method: "POST", body: JSON.stringify({ prompt }) }),
  approve: (id: string) => call<Reel>(`/reels/${id}/approve`, { method: "POST" }),
  reject: (id: string) => call<Reel>(`/reels/${id}/reject`, { method: "POST" }),
  retry: (id: string) => call<Reel>(`/reels/${id}/retry`, { method: "POST" }),
  cancel: (id: string) => call<Reel>(`/reels/${id}/cancel`, { method: "POST" }),
  higgsfieldStatus: () => call<HiggsfieldStatus>("/higgsfield/status"),
  higgsfieldConnect: () => call<{ authorize_url: string }>("/higgsfield/connect", { method: "POST" }),
  higgsfieldDisconnect: () => call<{ connected: boolean }>("/higgsfield/disconnect", { method: "POST" }),
  syncAnalytics: () =>
    call<{ ok: boolean; synced: number; error?: string; warnings?: string[] }>("/analytics/sync", {
      method: "POST",
    }),
};

export const ACTIVE: ReelStatus[] = ["approved", "generating", "generated", "publishing", "unclear"];

export const STAGE_LABEL: Record<ReelStatus, string> = {
  suggested: "Waiting for your yes",
  approved: "Queued",
  generating: "Generating video on Higgsfield (1/2)",
  generated: "Video ready",
  publishing: "Posting to Instagram (2/2)",
  unclear: "Confirming post",
  published: "Published",
  failed: "Failed",
  rejected: "Skipped",
};

export const STAGE_PROGRESS: Partial<Record<ReelStatus, number>> = {
  approved: 8,
  generating: 45,
  generated: 80,
  publishing: 92,
  unclear: 95,
  published: 100,
};

export const compact = (value: number) =>
  new Intl.NumberFormat("en-IN", { notation: "compact", maximumFractionDigits: 1 }).format(value || 0);

export const usd = (value: number) =>
  `$${(value || 0).toFixed(value && value < 1 ? 3 : 2)}`;
