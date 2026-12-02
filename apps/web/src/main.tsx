import React from "react";
import ReactDOM from "react-dom/client";
import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { goToLogin } from "./auth";
import { BrowserRouter } from "react-router";
import App from "./App";
import { DeskProvider } from "./DeskContext";
import "./styles.css";
import "./reels.css";
import "./insta.css";
import "./theme.css";
import "./theme-dark.generated.css";

// A 401 anywhere (session expired, or signed out in another tab) goes to /login.
const onAuthError = (error: unknown) => {
  const status = (error as { status?: number })?.status;
  const message = (error as Error)?.message ?? "";
  if (status === 401 || message === "Sign in required") goToLogin();
};

const queryClient = new QueryClient({
  queryCache: new QueryCache({ onError: onAuthError }),
  mutationCache: new MutationCache({ onError: onAuthError }),
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: true, staleTime: 3_000 } },
});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <DeskProvider>
          <App />
        </DeskProvider>
      </BrowserRouter>
    </QueryClientProvider>
  </React.StrictMode>,
);
