import React, { useState } from "react";
import { AlertCircle, Loader2, Lock } from "lucide-react";

const API_BASE =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") || "http://localhost:8000/api/v1";

interface LoginPageProps {
  onSuccess: (user: { username: string; role: string }) => void;
}

export const LoginPage: React.FC<LoginPageProps> = ({ onSuccess }) => {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/auth/login`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: username.trim(), password }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Sign-in failed (${res.status}).`);
      }
      const data = await res.json();
      onSuccess({ username: data.username, role: data.role });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-ss-bg px-4">
      <div className="w-full max-w-md rounded-2xl border border-ss-border bg-white p-8 shadow-lg">
        <div className="mb-6 flex flex-col items-center text-center">
          <img
            src="/stepsstone-logo.png"
            alt="StepsStone Promoters"
            className="mb-4 h-12 w-auto object-contain"
          />
          <h1 className="font-display text-xl font-bold text-ss-ink">
            Intelligence Platform
          </h1>
          <p className="mt-1 text-xs text-ss-muted">
            Sign in to access Infrastructure &amp; Search Intelligence
          </p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label
              htmlFor="ss-username"
              className="mb-1 block text-xs font-semibold text-ss-ink"
            >
              Username
            </label>
            <input
              id="ss-username"
              type="text"
              required
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="h-10 w-full rounded-xl border border-ss-border bg-white px-3 text-sm text-ss-ink focus:border-brand-600 focus:outline-none"
            />
          </div>

          <div>
            <label
              htmlFor="ss-password"
              className="mb-1 block text-xs font-semibold text-ss-ink"
            >
              Password
            </label>
            <input
              id="ss-password"
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="h-10 w-full rounded-xl border border-ss-border bg-white px-3 text-sm text-ss-ink focus:border-brand-600 focus:outline-none"
            />
          </div>

          {error && (
            <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="inline-flex h-10 w-full items-center justify-center gap-2 rounded-xl bg-brand-600 text-sm font-semibold text-white transition hover:bg-brand-700 disabled:opacity-60"
          >
            {loading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Signing in...
              </>
            ) : (
              <>
                <Lock className="h-4 w-4" />
                Sign In
              </>
            )}
          </button>
        </form>

        <p className="mt-6 text-center text-[11px] text-slate-400">
          StepsStone Promoters Pvt. Ltd. · Protected Internal Platform
        </p>
      </div>
    </div>
  );
};
