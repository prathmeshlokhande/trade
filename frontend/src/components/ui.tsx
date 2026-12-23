import type { ReactNode } from "react";

export function formatINR(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "N/A";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(value);
}

export function Panel({
  title,
  subtitle,
  right,
  children,
  className = "",
}: {
  title: string;
  subtitle?: string;
  right?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-xl border border-terminal-border bg-terminal-card p-4 shadow-sm ${className}`}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold tracking-wide text-slate-100">{title}</h2>
          {subtitle && <p className="mt-0.5 text-xs text-terminal-muted">{subtitle}</p>}
        </div>
        {right}
      </div>
      {children}
    </section>
  );
}

export function KpiCard({
  label,
  value,
  sub,
  tone = "default",
}: {
  label: string;
  value: string;
  sub?: string;
  tone?: "default" | "good" | "bad" | "warn" | "info";
}) {
  const toneClass = {
    default: "text-slate-100",
    good: "text-emerald-400",
    bad: "text-rose-400",
    warn: "text-amber-300",
    info: "text-sky-300",
  }[tone];

  return (
    <div className="rounded-xl border border-terminal-border bg-terminal-card p-3.5">
      <div className="text-[11px] font-medium uppercase tracking-wider text-terminal-muted">{label}</div>
      <div className={`mt-1.5 text-lg font-semibold tabular-nums ${toneClass}`}>{value}</div>
      {sub && <div className="mt-1 text-[11px] text-slate-400">{sub}</div>}
    </div>
  );
}

export function Badge({
  children,
  variant = "neutral",
}: {
  children: ReactNode;
  variant?: "neutral" | "paper" | "live" | "simulated" | "good" | "bad" | "warn";
}) {
  const styles = {
    neutral: "bg-slate-800 text-slate-200 border-slate-700",
    paper: "bg-sky-500/15 text-sky-300 border-sky-500/40",
    live: "bg-rose-500/20 text-rose-300 border-rose-500/50",
    simulated: "bg-amber-500/15 text-amber-300 border-amber-500/40",
    good: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
    bad: "bg-rose-500/15 text-rose-300 border-rose-500/40",
    warn: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  }[variant];

  return (
    <span className={`inline-flex items-center rounded-md border px-2 py-0.5 text-[11px] font-semibold tracking-wide ${styles}`}>
      {children}
    </span>
  );
}

export function EmptyState({
  title,
  description,
}: {
  title: string;
  description: string;
}) {
  return (
    <div className="rounded-lg border border-dashed border-terminal-border bg-terminal-surface/60 px-4 py-8 text-center">
      <div className="text-sm font-medium text-slate-200">{title}</div>
      <p className="mx-auto mt-1 max-w-xl text-xs text-terminal-muted">{description}</p>
    </div>
  );
}

export function DataStatusBadge({ status }: { status?: string | null }) {
  const s = (status || "DATA UNAVAILABLE").toUpperCase();
  let variant: "good" | "warn" | "bad" | "neutral" | "simulated" | "paper" = "neutral";
  if (s === "VERIFIED LIVE") variant = "good";
  else if (s === "DELAYED") variant = "paper";
  else if (s === "STALE") variant = "warn";
  else if (s === "SIMULATED") variant = "simulated";
  else if (s === "DISCONNECTED" || s === "DATA_CONFLICT" || s === "DATA UNAVAILABLE") variant = "bad";
  return <Badge variant={variant}>{s}</Badge>;
}

export function SimulatedNotice({ text, status }: { text?: string; status?: string }) {
  const s = (status || "DATA UNAVAILABLE").toUpperCase();
  const isLive = s === "VERIFIED LIVE";
  const boxClass = isLive
    ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-200"
    : s === "DELAYED"
      ? "border-sky-500/35 bg-sky-500/10 text-sky-200"
      : s === "SIMULATED"
        ? "border-amber-500/35 bg-amber-500/10 text-amber-200"
        : "border-rose-500/35 bg-rose-500/10 text-rose-200";
  return (
    <div className={`rounded-lg border px-3 py-2 text-xs ${boxClass}`}>
      <span className="font-semibold">{s}:</span>{" "}
      {text ?? "No fake, static, or cached market prices are displayed. Configure UPSTOX_ANALYTICS_TOKEN for verified Upstox V3 read-only live data."}
    </div>
  );
}
