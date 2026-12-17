/*
 * Sign in: a centred card with the ROIzor logo, the work email and the password. Laid out like affectUI's own sign-in
 * page, built from affectUI's TextField and Button. How the account is
 * checked is in src/lib/session.ts.
 */
import { useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/text-field";
import { Logo } from "@/components/studio/Logo";
import { ThemeToggle } from "@/components/studio/IconRail";
import { Icon } from "@/components/studio/Icon";
import { MailIcon } from "@/lib/icons";
import { navigate } from "@/lib/router";
import { isEmail, signIn } from "@/lib/session";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [password, setPassword] = useState("");
  // An error about a well-formed email belongs under the password
  const onPassword = isEmail(email);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (!email.trim()) return setError("Enter your work email.");
    if (!isEmail(email)) return setError("That doesn't look like an email address – check for typos.");
    if (!password) return setError("Enter your password.");
    setError(null);
    setBusy(true);
    signIn(email, password).then(
      () => navigate("/", { replace: true }),
      (e: Error) => {
        setError(e.message);
        setBusy(false);
      },
    );
  };

  return (
    <main className="login">
      <div className="login__corner">
        <ThemeToggle side="bottom" />
      </div>
      <form className="surface login__card" onSubmit={submit} noValidate aria-labelledby="login-title">
        <div className="login__brand">
          <Logo height={30} />
        </div>
        <div className="login__head">
          <h1 id="login-title" className="login__title">
            Sign in to ROIzor Studio
          </h1>
          <p className="muted login__sub">Design, check and run your use cases.</p>
        </div>
        <TextField
          label="Work email"
          type="email"
          name="email"
          autoComplete="email"
          inputMode="email"
          placeholder="you@company.com"
          prefix={<Icon icon={MailIcon} />}
          value={email}
          onChange={(e) => {
            setEmail(e.target.value);
            if (error) setError(null);
          }}
          error={error && !onPassword ? error : undefined}
          autoFocus
          disabled={busy}
        />
        <TextField
          label="Password"
          type="password"
          name="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => {
            setPassword(e.target.value);
            if (error) setError(null);
          }}
          error={error && onPassword ? error : undefined}
          disabled={busy}
        />
        <Button type="submit" variant="primary" size="lg" className="login__submit" loading={busy}>
          {busy ? "Signing in" : "Sign in"}
        </Button>
      </form>
    </main>
  );
}
