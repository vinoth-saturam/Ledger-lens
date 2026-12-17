/*
 * Who's signed in. The service checks the account and keeps the session in a cookie the page can't read.
 * The login page always asks for an email and a password. With APP_SIGN_IN=password the service checks both.
 * Otherwise the service checks only the email (this machine only), and this file lets one account through.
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

/*
 * SHA-256 of "email:password" for the one account the login page accepts. This is a check in the page, not a security
 * boundary: the service itself still accepts a registered email on its own. Use APP_SIGN_IN=password for that.
 */
const LOGIN_HASH = "fd4cbe2aa3411061d98b4f03ef09f49539751aa855b6b915c8e6d841c7370c42";

async function isTheAccount(email: string, password: string) {
  const bytes = new TextEncoder().encode(`${email.trim().toLowerCase()}:${password}`);
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return Array.from(digest, (b) => b.toString(16).padStart(2, "0")).join("") === LOGIN_HASH;
}

export async function signIn(email: string, password: string) {
  if ((await signInMode()) !== "password" && !(await isTheAccount(email, password)))
    throw new Error("Email or password is not right");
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
