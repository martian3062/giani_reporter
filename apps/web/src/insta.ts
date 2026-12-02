/** Instagram Reels dashboard: types and API calls. */

const API_URL = (import.meta.env.VITE_API_URL || "/api").replace(/\/$/, "");

export interface Kpi {
  value: number | null;
  previous: number | null;
  change_pct: number | null;
}

export interface Formulas {
  skip_rate: number | null;
  hook_rate: number | null;
  avg_watch_s: number | null;
  watch_ratio: number | null;
  views_per_viewer: number | null;
  err: number | null;
  share_rate: number | null;
  save_rate: number | null;
  follow_rate: number | null;
  link_ctr: number | null;
}

export interface ReelRow extends Formulas {
  media_id: string;
  reel_id: string;
  permalink: string;
  thumbnail_url: string;
  posted_at: string;
  title: string;
  content_pillar: string;
  hook_type: string;
  audio_type: string;
  duration_sec: number;
  is_boosted: boolean;
  views: number;
  reach: number;
  likes: number;
  comments: number;
  shares: number;
  saved: number;
  reposts: number;
  follows: number;
  profile_visits: number;
  website_clicks: number;
  leads: number;
  ad_spend: number;
  attributed_revenue: number;
  diagnostics: string[];
}

export interface Group {
  name: string;
  reels: number;
  views: number;
  avg_views: number;
  err: number | null;
}

export interface InstaDashboard {
  range: { days: number; start: string; end: string; pillar: string; media: string };
  account: { followers: number; last_sync: string };
  pillars: string[];
  kpis: Record<"views" | "reach" | "avg_skip_rate" | "new_follows" | "profile_link_taps" | "reels", Kpi>;
  formulas: Formulas;
  series: { day: string; views: number; reach: number; source: string }[];
  retention: { title: string; skip_rate: number | null; avg_watch_s: number | null; hook_rate: number | null }[];
  interactions: Record<"likes" | "comments" | "saved" | "shares" | "reposts", number>;
  interactions_by_reel: { title: string; likes: number; comments: number; saved: number; shares: number; reposts: number }[];
  breakdown: { pillar: Group[]; length: Group[] };
  funnel: { stage: string; value: number; pct_of_views: number | null; step_pct: number | null }[];
  reels: ReelRow[];
  data_notes: string[];
}

export type TagPatch = Partial<
  Pick<ReelRow, "content_pillar" | "hook_type" | "audio_type" | "duration_sec" | "is_boosted" | "website_clicks" | "leads" | "ad_spend" | "attributed_revenue">
>;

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
      /* non-JSON */
    }
    throw Object.assign(new Error(message), { status: response.status });
  }
  return (await response.json()) as T;
}

export const instaApi = {
  dashboard: (days: number, pillar: string, media: string) =>
    call<InstaDashboard>(`/instagram/dashboard?days=${days}&pillar=${encodeURIComponent(pillar)}&media=${media}`),
  tag: (mediaId: string, patch: TagPatch) =>
    call<Record<string, unknown>>(`/instagram/media/${mediaId}`, { method: "PATCH", body: JSON.stringify(patch) }),
  sync: () => call<{ ok: boolean; synced: number; error?: string; warnings?: string[] }>("/analytics/sync", { method: "POST" }),
};

export const PILLAR_OPTIONS = ["Trend news", "Educational", "Explainer", "Product", "BTS", "Opinion", "Owner idea"];
export const HOOK_OPTIONS = ["Question", "Bold Claim", "Stat / Number", "Visual", "Story", "Contrarian"];

export const fmt = (value: number | null | undefined, digits = 0) =>
  value === null || value === undefined
    ? "—"
    : new Intl.NumberFormat("en-IN", { notation: Math.abs(value) >= 10000 ? "compact" : "standard", maximumFractionDigits: digits }).format(value);

export const pct = (value: number | null | undefined, digits = 1) =>
  value === null || value === undefined ? "—" : `${value.toFixed(digits)}%`;
