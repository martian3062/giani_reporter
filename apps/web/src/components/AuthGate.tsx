import { useQuery } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import { AuthError, authApi } from "../auth";

/** Renders children only for a signed-in, allow-listed account. */
export function AuthGate({ children }: { children: ReactNode }) {
  const location = useLocation();
  const me = useQuery({ queryKey: ["me"], queryFn: authApi.me, retry: false, staleTime: 60_000, refetchInterval: 5 * 60_000 });
  if (me.isLoading) {
    return (
      <div className="auth-loading" role="status">
        <Loader2 className="spin" size={22} /> Checking your session…
      </div>
    );
  }
  if (me.error instanceof AuthError && me.error.status === 401) {
    const next = encodeURIComponent(location.pathname + location.search);
    return <Navigate to={`/login?next=${next}`} replace />;
  }
  return <>{children}</>;
}
