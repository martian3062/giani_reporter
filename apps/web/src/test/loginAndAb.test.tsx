import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { vi } from "vitest";
import { DeskProvider } from "../DeskContext";
import { ExperimentsPage } from "../pages/ExperimentsPage";
import { LoginPage } from "../pages/LoginPage";

const json = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }));
const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });

describe("Login page", () => {
  it("shows the server's refusal, then signs in and goes to the requested page", async () => {
    let attempts = 0;
    vi.stubGlobal("fetch", vi.fn((url: string) => {
      if (url.endsWith("/auth/login")) {
        attempts += 1;
        return attempts === 1
          ? json({ detail: "Email or password is incorrect, or this email is not authorised." }, 401)
          : json({ email: "owner@example.com" });
      }
      return json({ email: "owner@example.com", accounts_configured: true });
    }));
    render(
      <QueryClientProvider client={client()}>
        <MemoryRouter initialEntries={["/login?next=/experiments"]}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/experiments" element={<p>experiments page</p>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await userEvent.type(screen.getByLabelText(/email/i), "owner@example.com");
    await userEvent.type(screen.getByLabelText(/^password/i), "wrong-password");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not authorised/);

    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByText("experiments page")).toBeInTheDocument();
  });
});

describe("A/B tests page", () => {
  it("shows both variants, the statistics and the verdict", async () => {
    const arm = (id: string, rate: number, successes: number) => ({
      reel: { id, status: "published", title: `Variant ${id}`, hook: `hook ${id}`, caption: "", image_prompt: "", video_prompt: "", ig_permalink: "", error: "" },
      media_id: `m${id}`, permalink: "", successes, trials: 1000, unit: "views", rate,
    });
    vi.stubGlobal("fetch", vi.fn((url: string) => {
      if (url.endsWith("/experiments")) {
        return json({
          variables: { hook: "", caption: "", visual: "" },
          metrics: { hook_rate: "Hook rate (3-second hold)" },
          experiments: [{
            id: "e1", created_at: "", name: "Question vs claim", hypothesis: "Questions hold better", variable: "hook",
            metric: "hook_rate", status: "running", winner: "", notes: "",
            results: {
              metric_label: "Hook rate (3-second hold)", arms: { a: arm("a", 60, 600), b: arm("b", 75, 750) },
              state: "winner_b", verdict: "Variant B wins (p = 0.000) (+25.0% relative).", p_value: 0.00001, lift: 0.25,
              diff_pp: 15, ci95_pp: [11, 19], needed_per_arm: 400, more_needed: 0,
            },
          }],
        });
      }
      return json([]);
    }));
    render(
      <QueryClientProvider client={client()}>
        <MemoryRouter>
          <DeskProvider>
            <ExperimentsPage />
          </DeskProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Question vs claim")).toBeInTheDocument();
    expect(screen.getByText("60.0%")).toBeInTheDocument();
    expect(screen.getByText("75.0%")).toBeInTheDocument();
    expect(screen.getByText(/Variant B wins/)).toBeInTheDocument();
    expect(screen.getByText("< 0.001")).toBeInTheDocument();
    expect(screen.getByText("11.0 to 19.0 pp")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: /B wins/ })).toBeEnabled());
  });
});
