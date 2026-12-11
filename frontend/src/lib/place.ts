/*
 * Which of the rail's places to show when the Studio opens (the Playground unless a page outside it asks for another, e.g. the start screen) before it
 * navigates there.
 */
import type { RailId } from "@/components/studio/IconRail";

let pending: RailId | null = null;

export const askFor = (place: RailId) => (pending = place);

export function takePlace(): RailId {
  const place = pending ?? "playground";
  pending = null;
  return place;
}
