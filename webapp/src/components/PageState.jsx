export default function PageState({
  loading,
  error,
  empty,
  children,
  onRetry,
  title,
  description,
  action,
}) {
  if (loading)
    return (
      <div className="page-state card" role="status" aria-live="polite">
        <div className="state-skeleton" aria-hidden="true">
          <span />
          <span />
          <span />
        </div>
        <strong>Loading workspace…</strong>
      </div>
    );
  if (error)
    return (
      <div className="page-state card error" role="alert">
        <strong>Unable to load this workspace</strong>
        <p>{error}</p>
        {onRetry ? (
          <button type="button" className="btn" onClick={() => onRetry()}>
            Try again
          </button>
        ) : null}
      </div>
    );
  if (empty)
    return (
      <div className="page-state card">
        <strong>{title || "No records yet"}</strong>
        <p>
          {description || "Create the first record to begin this workflow."}
        </p>
        {action}
      </div>
    );
  return children;
}
