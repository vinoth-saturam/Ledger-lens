/* Times and amounts as the new panels show them: the person's clock, and rupees with Indian grouping. */
export const when = (t: number) => new Date(t).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

export const rupees = (v: number) => `₹${Math.round(v).toLocaleString("en-IN")}`;

export const words = (v: string) => v.replace(/_/g, " ").toLowerCase();

export const modeName: Record<string, string> = { test: "Test run", sandbox: "Sandbox run", live: "Live run", step: "Step run" };

export const stateTone = (state: string) => (state === "ok" || state === "sent" ? "success" : state === "failed" ? "danger" : "info") as "success" | "danger" | "info";
