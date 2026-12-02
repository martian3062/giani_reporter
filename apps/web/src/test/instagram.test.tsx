import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import { DeskProvider } from "../DeskContext";
import { InstagramDashboard } from "../pages/InstagramDashboard";

const kpi = (value: number | null, previous: number | null, change: number | null) => ({ value, previous, change_pct: change });
const formulas = { skip_rate: 40, hook_rate: 60, avg_watch_s: 4, watch_ratio: 80, views_per_viewer: 1.25, err: 10, share_rate: 1.6, save_rate: 2, follow_rate: 0.75, link_ctr: 10 };

const dashboard = {
  range: { days: 30, start: "", end: "", pillar: "all", media: "reels" },
  account: { followers: 120, last_sync: "2026-12-01T10:00:00Z" },
  pillars: ["Trend news"],
  kpis: {
    views: kpi(1500, 750, 100), reach: kpi(1200, 600, 100), avg_skip_rate: kpi(40, 50, -20),
    new_follows: kpi(10, 5, 100), profile_link_taps: kpi(6, null, null), reels: kpi(2, 1, 100),
  },
  formulas,
  series: [{ day: "2026-11-30", views: 1500, reach: 1200, source: "reels" }],
  retention: [{ title: "Reel a", skip_rate: 30, avg_watch_s: 4, hook_rate: 70 }],
  interactions: { likes: 70, comments: 8, saved: 16, shares: 12, reposts: 4 },
  interactions_by_reel: [{ title: "Reel a", likes: 70, comments: 8, saved: 16, shares: 12, reposts: 4 }],
  breakdown: { pillar: [{ name: "Trend news", reels: 2, views: 1500, avg_views: 750, err: 10 }], length: [] },
  funnel: [
    { stage: "Views", value: 1500, pct_of_views: 100, step_pct: null },
    { stage: "Profile visits", value: 50, pct_of_views: 3.33, step_pct: 3.33 },
    { stage: "Link / bio taps", value: 6, pct_of_views: 0.4, step_pct: 12 },
    { stage: "Leads / sales", value: 2, pct_of_views: 0.13, step_pct: 33.33 },
  ],
  reels: [{
    media_id: "m1", reel_id: "", permalink: "https://instagram.com/reel/m1", thumbnail_url: "", posted_at: "2026-11-30T10:00:00+0000",
    title: "Reel a", content_pillar: "Trend news", hook_type: "Question", audio_type: "", duration_sec: 5, is_boosted: false,
    views: 1000, reach: 800, likes: 70, comments: 8, shares: 12, saved: 16, reposts: 4, follows: 8, profile_visits: 40,
    website_clicks: 6, leads: 2, ad_spend: 0, attributed_revenue: 0, ...formulas, skip_rate: 62,
    diagnostics: ["Weak hook: over half skip in the first 3 seconds. Rework the opening visual or text."],
  }],
  data_notes: [],
};

const json = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));

describe("Instagram dashboard", () => {
  it("renders all five layers frameless and saves an inline tag edit", async () => {
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.includes("/instagram/dashboard")) return json(dashboard);
      if (url.includes("/instagram/media/m1") && init?.method === "PATCH") return json({ media_id: "m1" });
      return Promise.reject(new TypeError(`unexpected ${url}`));
    });
    vi.stubGlobal("fetch", fetchMock);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <DeskProvider>
            <InstagramDashboard />
          </DeskProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(await screen.findByText("1 · Executive overview")).toBeInTheDocument();
    for (const row of ["2 · Hook & retention", "3 · Engagement & virality", "4 · Business & conversion funnel", "5 · Reel-by-reel performance"]) {
      expect(screen.getByText(row)).toBeInTheDocument();
    }
    expect(screen.queryByRole("navigation", { name: "Primary" })).not.toBeInTheDocument();
    expect(screen.getByText("Total views").parentElement).toHaveTextContent("100.0% vs previous");
    expect(screen.getByText("Leads / sales")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /1 insight/ }));
    expect(screen.getByText(/Weak hook/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Content pillar"), { target: { value: "Educational" } });
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining("/instagram/media/m1"),
        expect.objectContaining({ method: "PATCH", body: JSON.stringify({ content_pillar: "Educational" }) }),
      ),
    );
  });
});
