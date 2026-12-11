import { lazy, Suspense, useEffect } from "react";
import { navigate, usePathname } from "@/lib/router";
import { useSession } from "@/lib/session";
import LoginPage from "@/pages/Login";
import OnboardingPage from "@/pages/Onboarding";
import StudioPage from "@/pages/Studio";
import { Splash } from "@/components/studio/Loading";
import { useUseCase } from "@/lib/spec";
import { useWorkspace } from "@/lib/workspace";

/** The reference page loads only when it's opened */
const ComponentsPage = lazy(() => import("@/pages/Components"));

export default function App() {
  const path = usePathname().replace(/\/+$/, "") || "/";
  const session = useSession();
  const { spec } = useUseCase();
  // The Studio draws once the service has said what this installation holds
  const { ready, error } = useWorkspace(session);
  // The Studio needs someone signed in, and a use case: without one, the start screen (/new) sets one up.
  // /login is only for signing in
  const to =
    session === undefined || (session && !ready)
      ? null
      : !session && path !== "/login" && path !== "/components"
      ? "/login"
      : session && path === "/login"
        ? "/"
        : session && path === "/" && !spec
          ? "/new"
          : null;
  useEffect(() => {
    if (to) navigate(to, { replace: true });
  }, [to]);

  if (path === "/components")
    return (
      <Suspense fallback={null}>
        <ComponentsPage />
      </Suspense>
    );
  if (session === undefined) return <Splash label="Loading ROIzor Studio…" />;
  if (!session) return <LoginPage />;
  if (!ready) return error ? <p role="alert" className="muted" style={{ padding: 24 }}>{error}</p> : <Splash label="Opening ROIzor Studio…" />;
  if (path === "/login" || to) return null;
  return path === "/new" ? <OnboardingPage /> : <StudioPage />;
}
