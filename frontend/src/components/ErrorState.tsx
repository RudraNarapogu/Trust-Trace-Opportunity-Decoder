interface ErrorStateProps {
  title: string;
  message: string;
  code?: string;
  requestId?: string | null;
  onRetry?: () => void;
  tone?: "error" | "warning";
}

export function ErrorState({
  title,
  message,
  code,
  requestId,
  onRetry,
  tone = "error",
}: ErrorStateProps) {
  const palette =
    tone === "warning"
      ? "border-amber-300 bg-amber-50 text-amber-900"
      : "border-red-300 bg-red-50 text-red-900";

  return (
    <div role="alert" className={`rounded-lg border p-4 text-sm ${palette}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <h3 className="font-semibold">{title}</h3>
          <p className="mt-1 whitespace-pre-wrap break-words opacity-90">{message}</p>
          {(code || requestId) && (
            <details className="mt-2 text-xs opacity-75">
              <summary className="cursor-pointer select-none font-medium">
                Technical details
              </summary>
              <div className="mt-1 space-y-0.5 font-mono">
                {code && <div>code: {code}</div>}
                {requestId && <div>request_id: {requestId}</div>}
              </div>
            </details>
          )}
        </div>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="shrink-0 rounded-md border border-current bg-white/80 px-3 py-1.5 text-xs font-medium hover:bg-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-slate-900"
          >
            Retry
          </button>
        )}
      </div>
    </div>
  );
}
