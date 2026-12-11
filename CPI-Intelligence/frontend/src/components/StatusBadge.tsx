interface StatusBadgeProps {
  status: string;
}

export function StatusBadge({ status }: StatusBadgeProps) {
  const normalized = status.toLowerCase();
  let classes = "bg-slate-100 text-slate-700 border-slate-200";
  let label = status;

  if (normalized === "provisional") {
    classes = "bg-amber-50 text-amber-800 border-amber-200";
    label = "Provisional";
  } else if (normalized === "final") {
    classes = "bg-emerald-50 text-emerald-800 border-emerald-200";
    label = "Final";
  } else if (normalized === "unknown") {
    classes = "bg-slate-100 text-slate-600 border-slate-200";
    label = "Release status unspecified";
  } else if (normalized === "valid") {
    classes = "bg-emerald-50 text-emerald-800 border-emerald-200";
    label = "Verified";
  }

  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${classes}`}>
      {label}
    </span>
  );
}
