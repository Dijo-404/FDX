const TONE_BY_STATUS = {
  active: "success",
  sent: "success",
  completed: "success",
  awaiting_approval: "warning",
  uploading: "warning",
  auto_send_pending: "warning",
  delivering: "warning",
  processing_failed: "danger",
  processed: "success",
  matched: "success",
  ready: "success",
  delivered: "success",
  verified: "success",
  accepted: "success",
  healthy: "success",
  high: "success",
  inactive: "danger",
  suspended: "danger",
  failed: "danger",
  expired: "danger",
  low: "danger",
  "no-face": "danger",
  processing: "warning",
  pending: "warning",
  invited: "warning",
  preparing: "warning",
  degraded: "warning",
  review: "warning",
};

export default function Badge({ status, children }) {
  const normalized = String(status ?? "pending").toLowerCase();
  const tone = TONE_BY_STATUS[normalized] ?? "warning";
  return (
    <span className={`badge ${tone}`}>
      <span className="dot" />
      {children ?? normalized.replaceAll("_", " ")}
    </span>
  );
}
