import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import { DeskProvider } from "../DeskContext";
import { ReelsPage } from "../pages/ReelsPage";

const reel = {
  id: "reel_1", created_at: "2026-11-29T05:00:00+00:00", updated_at: "", origin: "trend", status: "suggested",
  title: "Chips that think", hook: "Your phone is getting a brain", concept: "On-device AI is trending",
  image_prompt: "glowing chip", video_prompt: "push in", caption: "On-device AI is here.", hashtags: ["ai"],
  trend_reference: "AI chips (50K+)", score: 8, user_prompt: "", reasoning_source: "muse", image_url: "",
  video_url: "", estimated_credits: 0, credits_spent: 0, ig_permalink: "", error: "", approved_at: "", published_at: "",
};

const dashboard = {
  readiness: { muse: true, higgsfield: true, instagram: true, instagram_publish_enabled: true, r2: false, dashboard_password: true, automation_key: true },
  counts: {}, active: 0, published_today: 0, daily_post_limit: 5,
  budgets: {
    higgsfield: { connected: true, credits_used_today: 5, credit_limit: 20, model: "grok_video_v15_lite", duration: 5 },
    reasoning: { usd_used_month: 0.5, usd_limit: 30, model: "muse-spark-1.3" },
    hosting: { total_usd: 5, app_usd: 2, n8n_usd: 2 },
  },
  analytics: { totals: {}, engagement_rate: 0, followers: 0, history: [], top_posts: [], posts: [] },
  spend_by_day: [], runs: [],
};

function renderPage(fetchMock: ReturnType<typeof vi.fn>) {
  vi.stubGlobal("fetch", fetchMock);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <DeskProvider>
          <ReelsPage />
        </DeskProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const json = (body: unknown) => Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));

describe("Reels autopilot page", () => {
  it("shows the idea, the budgets, the missing key, and approves with one click", async () => {
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url.endsWith("/reels/dashboard")) return json(dashboard);
      if (url.endsWith("/higgsfield/status"))
        return json({ connected: true, account: "", connected_at: "", model: "grok_video_v15_lite", daily_credit_limit: 20, credits: 62, plan: "lite" });
      if (url.includes("/reels/reel_1/approve")) return json({ ...reel, status: "approved" });
      if (url.includes("/reels?")) return json([reel]);
      return Promise.reject(new TypeError(`unexpected ${init?.method ?? "GET"} ${url}`));
    });
    renderPage(fetchMock);

    expect(await screen.findByText("Chips that think")).toBeInTheDocument();
    expect(screen.getByText("5 / 20 credits")).toBeInTheDocument();
    expect(screen.getByText("Auto-posting")).toHaveClass("is-ok");
    expect(await screen.findByText(/62 credits left/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /yes, make this reel/i }));
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/reels/reel_1/approve"), expect.objectContaining({ method: "POST" })),
    );
  });
});
