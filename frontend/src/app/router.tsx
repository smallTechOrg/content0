// Every route of the app. Features are imported from their entry component (features/<name>/index.tsx); each
// slice replaces its placeholder without touching this file. Phase 2: calendar (P2-F), review (P2-G),
// properties (P2-H); phase 4: performance.
import { createBrowserRouter, Navigate } from "react-router";

import BrandPage from "../features/brands";
import CalendarPage from "../features/calendar";
import ConnectionsPage from "../features/connections";
import CreatePage from "../features/create";
import LibraryPage from "../features/library";
import PerformancePage from "../features/performance";
import PostPage from "../features/posts";
import PropertiesPage from "../features/properties";
import ReviewPage from "../features/review";
import VideoEditorPage from "../features/video";
import SetupPage from "../features/setup";
import UploadPage from "../features/upload";
import { EmptyState, Spinner } from "../ui";
import { useBrands } from "./session";
import { Shell } from "./shell";

/**
 * "/" goes to /setup when the tenant has no brand, or when none of its brands has a saved version, else to /library.
 */
function Home() {
  const { brands, loading } = useBrands();
  if (loading) {
    return (
      <p className="flex items-center gap-2 text-sm text-slate-600">
        <Spinner /> Loading…
      </p>
    );
  }
  // No saved brand yet: always the one-screen quick start (an unsaved draft from an earlier try must not drop a
  // newcomer into the advanced wizard).
  if (brands.every((b) => b.version === null)) return <Navigate to="/setup" replace />;
  return <Navigate to="/library" replace />;
}

function NotFound() {
  return <EmptyState testId="not-found" title="This page does not exist" text="Use the navigation to get back." />;
}

export const router = createBrowserRouter([
  {
    path: "/",
    element: <Shell />,
    children: [
      { index: true, element: <Home /> },
      { path: "setup", element: <SetupPage /> },
      { path: "setup/:brandId", element: <SetupPage /> },
      { path: "brands/:id", element: <BrandPage /> },
      { path: "create", element: <CreatePage /> },
      { path: "upload", element: <UploadPage /> },
      { path: "posts/:id", element: <PostPage /> },
      { path: "posts/:id/video", element: <VideoEditorPage /> },
      { path: "library", element: <LibraryPage /> },
      { path: "calendar", element: <CalendarPage /> },
      { path: "review", element: <ReviewPage /> },
      { path: "properties", element: <PropertiesPage /> },
      { path: "performance", element: <PerformancePage /> },
      { path: "connections", element: <ConnectionsPage /> },
      { path: "*", element: <NotFound /> },
    ],
  },
]);
