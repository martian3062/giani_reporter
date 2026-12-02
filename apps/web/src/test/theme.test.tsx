import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ThemeToggle } from "../components/ThemeToggle";
import { applyTheme, currentTheme } from "../theme";

describe("Theme switch", () => {
  beforeEach(() => {
    delete document.documentElement.dataset.theme;
    document.documentElement.classList.remove("theme-ready");
  });

  it("starts light, flips to dark and back, and remembers the choice", async () => {
    render(<ThemeToggle />);
    const button = screen.getByRole("button", { name: /switch to dark mode/i });
    expect(currentTheme()).toBe("light");
    expect(button).toHaveAttribute("aria-pressed", "false");

    await userEvent.click(button);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem("giani-theme")).toBe("dark");
    expect(screen.getByRole("button", { name: /switch to light mode/i })).toHaveAttribute("aria-pressed", "true");

    await userEvent.click(screen.getByRole("button", { name: /switch to light mode/i }));
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(localStorage.getItem("giani-theme")).toBe("light");
  });

  it("updates the browser theme colour and enables the transition class", () => {
    const meta = document.createElement("meta");
    meta.name = "theme-color";
    meta.content = "#f3eef8";
    document.head.appendChild(meta);
    applyTheme("dark");
    expect(meta.content).toBe("#0b0b0d");
    expect(document.documentElement.classList.contains("theme-ready")).toBe(true);
    meta.remove();
  });
});
