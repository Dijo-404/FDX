const LABELS = {
  uploading: "Uploading photos",
  processing: "Processing photos",
  processing_failed: "Processing needs attention",
  awaiting_approval: "Awaiting email approval",
  auto_send_pending: "Automatic delivery pending",
  delivering: "Sending galleries",
  delivered: "Galleries delivered",
  no_matches: "No matching galleries yet",
  no_photos: "Ready for photos",
};

export function eventWorkflow(event) {
  const readiness = event?.deliveryReadiness;
  const total = readiness?.photosTotal ?? event?.photos ?? 0;
  const completed = Math.min(total, Math.max(0, readiness?.photosReady ?? 0));
  return {
    label: LABELS[readiness?.state] ?? "Checking event progress",
    state: readiness?.state ?? "pending",
    percent: total > 0 ? Math.round((completed * 100) / total) : 0,
    completed,
    total,
    canApprove:
      readiness?.ready === true &&
      ["awaiting_approval", "auto_send_pending"].includes(readiness.state),
  };
}
