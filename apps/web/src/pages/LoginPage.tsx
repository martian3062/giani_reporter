import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Eye, EyeOff, Loader2, Lock, Mail, ShieldCheck } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { authApi } from "../auth";
import { ShaderBackground } from "../components/ShaderBackground";
import { ThemeToggle } from "../components/ThemeToggle";

export function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const next = params.get("next");
  const target = next && next.startsWith("/") && !next.startsWith("//") ? next : "/reels";

  const login = useMutation({
    mutationFn: () => authApi.login(email.trim(), password),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      navigate(target, { replace: true });
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (email.trim() && password) login.mutate();
  };

  return (
    <div className="login-page">
      <ShaderBackground />
      <div className="login-theme"><ThemeToggle /></div>
      <main className="login-wrap">
        <section className="login-brand" aria-hidden="true">
          <div className="clay-orb">G</div>
          <h1>Giani<br />Signal Desk</h1>
          <p>Reels autopilot · Instagram analytics · A/B tests</p>
        </section>

        <form className="login-card glass clay" onSubmit={submit} noValidate>
          <div className="login-head">
            <span className="clay-badge"><ShieldCheck size={18} /></span>
            <div>
              <h2>Sign in</h2>
              <p>Access is limited to three authorised accounts.</p>
            </div>
          </div>

          <label className="clay-field">
            <span>Email</span>
            <div className="clay-input">
              <Mail size={17} aria-hidden="true" />
              <input type="email" autoComplete="username" required autoFocus value={email}
                onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" />
            </div>
          </label>

          <label className="clay-field">
            <span>Password</span>
            <div className="clay-input">
              <Lock size={17} aria-hidden="true" />
              <input type={show ? "text" : "password"} autoComplete="current-password" required value={password}
                onChange={(e) => setPassword(e.target.value)} placeholder="••••••••••••" />
              <button type="button" className="clay-icon-btn" onClick={() => setShow((v) => !v)} aria-label={show ? "Hide password" : "Show password"}>
                {show ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
          </label>

          {login.isError ? <p className="login-error" role="alert">{(login.error as Error).message}</p> : null}

          <button type="submit" className="clay-button" disabled={login.isPending || !email.trim() || !password}>
            {login.isPending ? <Loader2 size={18} className="spin" /> : null}
            Sign in <ArrowRight size={18} />
          </button>

          <p className="login-foot">Sessions last 7 days. Five wrong attempts lock sign-in for 15 minutes.</p>
        </form>
      </main>
    </div>
  );
}
