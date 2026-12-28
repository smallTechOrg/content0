// Every route of the app. Features are imported from their entry component (features/<name>/index.tsx); each
// slice replaces its placeholder without touching this file. Phase 2: calendar (P2-F), review (P2-G),
// properties (P2-H); phase 4: performance.
import { createBrowserRouter, Link, Navigate } from "react-router";

import AddPostPage from "../features/add";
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
import { linkButtonClass } from "../features/posts/shared";
import SetupPage from "../features/setup";
import UploadPage from "../features/upload";
import { EmptyState, Spinner } from "../ui";
import { useBrands, useSession } from "./session";
import { Shell } from "./shell";

/**
 * "/" goes to /setup when the tenant has no brand, or when none of its brands has a saved version, else to the
 * Calendar: what goes out and when is the first thing to see (A235).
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
  return <Navigate to="/calendar" replace />;
}

/** Making posts with the agent can be switched off (A233): its page then says so instead of half working. */
function Create() {
  const { session, loading } = useSession();
  if (loading) return <Spinner />;
  if (session?.capabilities.create) return <CreatePage />;
  return (
    <EmptyState
      testId="create-off"
      title="Making posts here is switched off for now"
      text="Bring in finished posts from Figma or as files, and schedule them."
      action={
        <Link to="/add" className={linkButtonClass("primary")}>
          Add posts
        </Link>
      }
    />
  );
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
      { path: "create", element: <Create /> },
      { path: "add", element: <AddPostPage /> },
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
