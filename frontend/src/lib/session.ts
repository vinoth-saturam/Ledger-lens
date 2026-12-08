/*
 * Who's signed in. The service checks the account and keeps the session in a cookie the page can't read.
 * By default an account's email is enough (this machine only); with APP_SIGN_IN=password it asks for the
 * password too.
 */
import { useSyncExternalStore } from "react";
import { api } from "@/lib/backend";

export type Session = { email: string; name: string; role: string };

/** undefined until the service has been asked */
let current: Session | null | undefined;
let asking = false;
const listeners = new Set<() => void>();

const set = (next: Session | null) => {
  current = next;
  listeners.forEach((l) => l());
};

/** A plausible email address: something@domain.tld */
export const isEmail = (v: string) => /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v.trim());

export const signInMode = () => api<{ mode: "email" | "password" }>("/auth/mode").then((r) => r.mode);

export async function signIn(email: string, password = "") {
  set(await api<Session>("/auth/login", "POST", { email: email.trim().toLowerCase(), password }));
}

export function signOut() {
  void api("/auth/logout", "POST").finally(() => window.location.assign("/login"));
}

/** The session ran out */
export const expired = () => set(null);

export function useSession(): Session | null | undefined {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      if (current === undefined && !asking) {
        asking = true;
        api<Session>("/auth/me").then(set, () => set(null));
      }
      return () => void listeners.delete(l);
    },
    () => current,
  );
}
