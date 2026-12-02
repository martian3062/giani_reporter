import { Navigate, Route, Routes } from "react-router";
import { AppShell } from "./components/AppShell";
import { AuthGate } from "./components/AuthGate";
import { ExperimentsPage } from "./pages/ExperimentsPage";
import { LoginPage } from "./pages/LoginPage";
import { AnalyticsPage } from "./pages/AnalyticsPage";
import { InstagramDashboard } from "./pages/InstagramDashboard";
import { LibraryPage } from "./pages/LibraryPage";
import { OverviewPage } from "./pages/OverviewPage";
import { PostStudioPage } from "./pages/PostStudioPage";
import { ReelsPage } from "./pages/ReelsPage";
import { ResearchPage } from "./pages/ResearchPage";
import { RunsPage } from "./pages/RunsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { StudioPage } from "./pages/StudioPage";

export default function App() {
  return (
    <Routes>
      <Route path="login" element={<LoginPage />} />
      {/* Frameless: full viewport, no desk navigation. */}
      <Route path="instagram" element={<AuthGate><InstagramDashboard /></AuthGate>} />
      <Route element={<AuthGate><AppShell /></AuthGate>}>
        <Route index element={<OverviewPage />} />
        <Route path="reels" element={<ReelsPage />} />
        <Route path="analytics" element={<AnalyticsPage />} />
        <Route path="experiments" element={<ExperimentsPage />} />
        <Route path="research" element={<ResearchPage />} />
        <Route path="studio" element={<StudioPage />} />
        <Route path="posts" element={<PostStudioPage />} />
        <Route path="library" element={<LibraryPage />} />
        <Route path="runs" element={<RunsPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
