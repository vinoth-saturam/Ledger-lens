/*
 * Which of the rail's places to show when the Studio opens (the Playground unless a page outside it asks for another, e.g. the start screen, which asks for the canvas) before it
 * navigates there.
 */
import type { RailId } from "@/components/studio/IconRail";

let pending: RailId | null = null;

export const askFor = (place: RailId) => (pending = place);

/** Where the Optimization studio remembers that it was showing its Overview (a list of use cases, not a canvas) */
export const OVERVIEW_KEY = "roizor-studio-overview";

/** Open the Studio on the canvas of the use case on screen: the Optimization studio, not its Overview, and not the Playground */
export function askForCanvas() {
  sessionStorage.setItem(OVERVIEW_KEY, "0");
  askFor("optimization");
}

export function takePlace(): RailId {
  const place = pending ?? "playground";
  pending = null;
  return place;
}
