import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import App from "../App";
import { DeskProvider } from "../DeskContext";

/** A query client that already knows the user is signed in (skips the login gate). */
const signedInClient = () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["me"], { email: "tester@example.com", accounts_configured: true });
  return client;
};

const renderRoute = (route: string) =>
  render(
    <QueryClientProvider client={signedInClient()}>
    <MemoryRouter initialEntries={[route]}>
      <DeskProvider>
        <App />
      </DeskProvider>
    </MemoryRouter>
    </QueryClientProvider>,
  );

describe("Signal Desk smoke routes", () => {
  it("renders the overview with the canonical Mira identity", () => {
    renderRoute("/");

    expect(
      screen.getByRole("heading", {
        name: /good evening\. the desk is live\./i,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /mira, the giani ai news anchor/i }),
    ).toHaveAttribute("src", "/anchor/mira-anchor-vertical.png");
    // The rundown count now lives on the Research tab of the horizontal nav.
    expect(screen.getByRole("link", { name: /research\s*3/i })).toBeInTheDocument();
  });

  it("keeps the daily rundown capped at exactly three stories", async () => {
    const user = userEvent.setup();
    renderRoute("/research");

    expect(
      screen.getByRole("heading", { name: /find the signal/i }),
    ).toBeInTheDocument();

    await user.click(
      screen.getAllByRole("button", { name: /add to rundown/i })[0],
    );

    expect(
      await screen.findByText(
        /the rundown is full\. deselect one story before adding another/i,
      ),
    ).toBeInTheDocument();
  });

  it("blocks script generation when the human angle is empty", async () => {
    const user = userEvent.setup();
    renderRoute("/studio");

    const angle = screen.getByRole("textbox", {
      name: /one-sentence angle/i,
    });
    await user.clear(angle);
    await user.click(
      screen.getByRole("button", { name: /generate structured draft/i }),
    );

    expect(
      await screen.findByText(/the angle must be one complete sentence/i),
    ).toBeInTheDocument();
  });
});
