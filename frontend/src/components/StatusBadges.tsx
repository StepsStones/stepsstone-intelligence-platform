import React from "react";
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  Clock,
  FileWarning,
  Gavel,
  Newspaper,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  ShieldQuestion,
} from "lucide-react";

const STATUS_STYLES: Record<string, { label: string; classes: string }> = {
  new: {
    label: "Newly Announced",
    classes: "bg-sky-50 text-sky-700 border-sky-200",
  },
  ongoing: {
    label: "Ongoing",
    classes: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
  completed: {
    label: "Completed",
    classes: "bg-indigo-50 text-indigo-700 border-indigo-200",
  },
  proposed: {
    label: "Proposed",
    classes: "bg-slate-100 text-slate-700 border-slate-200",
  },
  awaiting_approval: {
    label: "Awaiting Approval",
    classes: "bg-amber-50 text-amber-800 border-amber-200",
  },
};

const VERIFICATION_STYLES: Record<string, { label: string; classes: string }> = {
  verified: {
    label: "Verified",
    classes: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
  partially_verified: {
    label: "Partially Verified",
    classes: "bg-amber-50 text-amber-700 border-amber-200",
  },
  unverified: {
    label: "Unverified",
    classes: "bg-rose-50 text-rose-700 border-rose-200",
  },
};

const CONFIDENCE_STYLES: Record<string, { label: string; classes: string }> = {
  high: {
    label: "High Confidence",
    classes: "bg-emerald-50 text-emerald-700 border-emerald-200",
  },
  medium: {
    label: "Medium Confidence",
    classes: "bg-amber-50 text-amber-700 border-amber-200",
  },
  low: {
    label: "Low Confidence",
    classes: "bg-slate-100 text-slate-700 border-slate-300",
  },
};

export const ProjectStatusBadge: React.FC<{ status: string }> = ({ status }) => {
  const cfg = STATUS_STYLES[status] || {
    label: status,
    classes: "bg-slate-100 text-slate-700 border-slate-200",
  };
  return (
    <span
      className={`inline-flex w-fit items-center gap-1.5 whitespace-nowrap rounded-md border px-2 py-0.5 text-[11px] font-medium leading-4 ${cfg.classes}`}
    >
      {status === "completed" ? (
        <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden="true" />
      ) : (
        <Clock className="h-3 w-3 shrink-0" aria-hidden="true" />
      )}
      <span>{cfg.label}</span>
    </span>
  );
};

export const VerificationBadge: React.FC<{ status: string }> = ({ status }) => {
  const cfg = VERIFICATION_STYLES[status] || VERIFICATION_STYLES.unverified;
  return (
    <span
      className={`inline-flex w-fit items-center gap-1.5 whitespace-nowrap rounded-md border px-2 py-0.5 text-[11px] font-medium leading-4 ${cfg.classes}`}
    >
      {status === "verified" ? (
        <ShieldCheck className="h-3 w-3 shrink-0" aria-hidden="true" />
      ) : status === "partially_verified" ? (
        <ShieldAlert className="h-3 w-3 shrink-0" aria-hidden="true" />
      ) : (
        <ShieldQuestion className="h-3 w-3 shrink-0" aria-hidden="true" />
      )}
      <span>{cfg.label}</span>
    </span>
  );
};

export const SourceSupportBadge: React.FC<{
  officialCount: number;
  secondaryCount: number;
}> = ({ officialCount, secondaryCount }) => {
  if (officialCount > 0) {
    return (
      <span className="inline-flex w-fit items-center gap-1.5 whitespace-nowrap rounded-md border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium leading-4 text-emerald-800">
        <ShieldCheck className="h-3 w-3 shrink-0" aria-hidden="true" />
        <span>Officially supported ({officialCount})</span>
      </span>
    );
  }
  if (secondaryCount > 0) {
    return (
      <span className="inline-flex w-fit items-center gap-1.5 whitespace-nowrap rounded-md border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium leading-4 text-amber-800">
        <Newspaper className="h-3 w-3 shrink-0" aria-hidden="true" />
        <span>Secondary-source supported ({secondaryCount})</span>
      </span>
    );
  }
  return (
    <span className="inline-flex w-fit items-center gap-1.5 whitespace-nowrap rounded-md border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-medium leading-4 text-rose-800">
      <ShieldQuestion className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span>Unverified</span>
    </span>
  );
};

export const TenderStatusBadge: React.FC<{
  tenderStatus: string | null | undefined;
}> = ({ tenderStatus }) => {
  const statusVal = tenderStatus || "Not Published";
  if (statusVal === "Cancelled" || statusVal === "Annulled") {
    return (
      <span className="inline-flex w-fit items-center gap-1.5 whitespace-nowrap rounded-md border border-rose-300 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold leading-4 text-rose-800">
        <Ban className="h-3 w-3 shrink-0" aria-hidden="true" />
        <span>{statusVal === "Annulled" ? "Cancelled / Annulled tender" : "Cancelled tender"}</span>
      </span>
    );
  }
  if (statusVal === "Re-Tendered") {
    return (
      <span className="inline-flex w-fit items-center gap-1.5 whitespace-nowrap rounded-md border border-violet-300 bg-violet-50 px-2 py-0.5 text-[11px] font-semibold leading-4 text-violet-800">
        <RefreshCw className="h-3 w-3 shrink-0" aria-hidden="true" />
        <span>Re-tendered</span>
      </span>
    );
  }
  if (statusVal === "Awarded") {
    return (
      <span className="inline-flex w-fit items-center gap-1.5 whitespace-nowrap rounded-md border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold leading-4 text-emerald-800">
        <Gavel className="h-3 w-3 shrink-0" aria-hidden="true" />
        <span>Tender Awarded</span>
      </span>
    );
  }
  if (statusVal === "Not Published") {
    return null;
  }
  return (
    <span className="inline-flex w-fit items-center gap-1.5 whitespace-nowrap rounded-md border border-sky-200 bg-sky-50 px-2 py-0.5 text-[11px] font-medium leading-4 text-sky-800">
      <Gavel className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span>{statusVal}</span>
    </span>
  );
};

export const ConflictBadge: React.FC<{ hasConflict?: boolean }> = ({ hasConflict }) => {
  if (!hasConflict) return null;
  return (
    <span className="inline-flex w-fit items-center gap-1.5 whitespace-nowrap rounded-md border border-rose-300 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold leading-4 text-rose-800">
      <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span>Conflicting</span>
    </span>
  );
};

export const ChainageStatusBadge: React.FC<{
  status?: string | null;
}> = ({ status }) => {
  if (!status) return null;
  if (status === "mismatch_flagged") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-rose-300 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-800">
        <FileWarning className="h-3 w-3 shrink-0" aria-hidden="true" />
        <span>Chainage mismatch</span>
      </span>
    );
  }
  if (status === "consistent") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-800">
        <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden="true" />
        <span>Chainage consistent</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-600">
      <ShieldQuestion className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span>Chainage unverified</span>
    </span>
  );
};

export const ConfidenceBadge: React.FC<{ level: string | null; score?: number | null }> = ({
  level,
  score,
}) => {
  if (!level) return null;
  const cfg = CONFIDENCE_STYLES[level] || CONFIDENCE_STYLES.medium;
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${cfg.classes}`}
    >
      {cfg.label}
      {typeof score === "number" ? ` (${Math.round(score * 100)}%)` : ""}
    </span>
  );
};
