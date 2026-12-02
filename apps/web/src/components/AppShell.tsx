import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  AudioLines,
  BarChart3,
  CircleGauge,
  Clapperboard,
  FlaskConical,
  Instagram,
  LogOut,
  Menu,
  Radio,
  Settings,
  Split,
  X,
} from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { authApi } from "../auth";
import { useDesk } from "../DeskContext";
import { ShaderBackground } from "./ShaderBackground";
import { StatusChip } from "./StatusChip";
import { ThemeToggle } from "./ThemeToggle";
import { Toasts } from "./Toasts";

const navItems = [
  { to: "/reels", label: "Reels", icon: Clapperboard },
  { to: "/instagram", label: "IG Dashboard", icon: Instagram },
  { to: "/experiments", label: "A/B Tests", icon: Split },
  { to: "/analytics", label: "Analytics", icon: BarChart3 },
  { to: "/", label: "Overview", icon: CircleGauge, end: true },
  { to: "/research", label: "Research", icon: FlaskConical },
  { to: "/studio", label: "Studio", icon: AudioLines },
  { to: "/posts", label: "Posts", icon: Instagram },
  { to: "/library", label: "Library", icon: Archive },
  { to: "/runs", label: "Runs", icon: Radio },
  { to: "/settings", label: "Settings", icon: Settings },
];

export function AppShell() {
  const { mode, overview } = useDesk();
  const [menuOpen, setMenuOpen] = useState(false);
  const [now, setNow] = useState(new Date());
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const me = useQuery({ queryKey: ["me"], queryFn: authApi.me, retry: false, staleTime: 60_000 });

  useEffect(() => setMenuOpen(false), [location.pathname]);
  useEffect(() => {
    const interval = window.setInterval(() => setNow(new Date()), 30_000);
    return () => window.clearInterval(interval);
  }, []);

  const signOut = async () => {
    await authApi.logout().catch(() => undefined);
    queryClient.clear();
    navigate("/login", { replace: true });
  };

  const timeLabel = now.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false });
  const email = me.data?.email && me.data.email !== "local" ? me.data.email : "";

  return (
    <div className="shell">
      <ShaderBackground />
      <a className="skip-link" href="#main-content">Skip to content</a>

      <header className="hnav glass">
        <NavLink to="/reels" className="hnav-brand" aria-label="Giani Signal Desk home">
          <span className="clay-orb clay-orb-sm">G</span>
          <span>
            <b>GIANI</b>
            <small>Signal Desk</small>
          </span>
        </NavLink>

        <nav className={`hnav-links ${menuOpen ? "is-open" : ""}`} aria-label="Primary">
          {navItems.map(({ to, label, icon: Icon, end }) => (
            <NavLink key={to} to={to} end={end} className={({ isActive }) => (isActive ? "hnav-link active" : "hnav-link")}>
              <Icon size={16} strokeWidth={1.9} aria-hidden="true" />
              <span>{label}</span>
              {label === "Research" && overview.selected_count > 0 ? <span className="nav-count">{overview.selected_count}</span> : null}
            </NavLink>
          ))}
        </nav>

        <div className="hnav-right">
          <StatusChip status={mode} />
          <span className="hnav-clock"><b>{timeLabel}</b> IST</span>
          {email ? (
            <span className="hnav-user" title={email}>
              <span className="hnav-avatar">{email[0].toUpperCase()}</span>
              <span className="hnav-email">{email}</span>
            </span>
          ) : null}
          <ThemeToggle />
          <button type="button" className="clay-icon-btn" onClick={signOut} aria-label="Sign out" title="Sign out">
            <LogOut size={16} />
          </button>
          <button type="button" className="clay-icon-btn hnav-burger" aria-label={menuOpen ? "Close menu" : "Open menu"}
            aria-expanded={menuOpen} onClick={() => setMenuOpen((v) => !v)}>
            {menuOpen ? <X size={18} /> : <Menu size={18} />}
          </button>
        </div>
      </header>

      <main id="main-content" className="shell-main" tabIndex={-1}>
        <Outlet />
      </main>
      <Toasts />
    </div>
  );
}
