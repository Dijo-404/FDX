import { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { usePlatform } from "../context/PlatformContext";
import useAsyncAction from "../hooks/useAsyncAction";
import { eventWorkflow } from "../lib/eventWorkflow";
import Badge from "./Badge";
import ConfirmAction from "./ConfirmAction";
import Icon from "./Icon";

export default function EventDeliveryPanel({
  event,
  onUpdated,
  compact = false,
}) {
  const { user } = useAuth();
  const { approveEventDelivery, updateEventDelivery } = usePlatform();
  const action = useAsyncAction();
  const [confirmation, setConfirmation] = useState("");
  const [notice, setNotice] = useState("");
  const workflow = eventWorkflow(event);
  const readiness = event.deliveryReadiness ?? {};
  const admin = user?.role === "org_admin";
  const expired = event.status === "expired";

  async function apply(kind) {
    await action.run(async () => {
      setNotice("");
      if (kind === "approve") {
        const result = await approveEventDelivery(event.id);
        const count = result.data?.deliveries_queued ?? 0;
        setNotice(
          count
            ? `${count} gallery ${count === 1 ? "email queued" : "emails queued"}. Delivery status updates below.`
            : "No new gallery emails needed. Existing deliveries remain in the queue.",
        );
      } else {
        await updateEventDelivery(event.id, kind === "enable");
        setNotice(
          kind === "enable"
            ? "Automatic sending enabled. Gallery emails will be queued after all photos finish processing."
            : "Manual approval enabled. New gallery emails will wait for your approval.",
        );
      }
      setConfirmation("");
      await onUpdated?.();
    });
  }

  return (
    <section
      className={`card section event-delivery-panel${compact ? " compact" : ""}`}
    >
      <div className="section-head">
        <div>
          <p className="eyebrow">
            {compact ? "Event delivery" : "Processing & email approval"}
          </p>
          <h3>
            {compact ? (
              <Link to={`/organization/events/${event.id}`}>{event.name}</Link>
            ) : (
              workflow.label
            )}
          </h3>
          <p>
            {compact
              ? workflow.label
              : "All uploads and face processing must finish before gallery emails can be sent."}
          </p>
        </div>
        <Badge status={workflow.state}>{workflow.label}</Badge>
      </div>
      <div className="delivery-progress-summary">
        <span>
          <strong>{workflow.completed.toLocaleString()}</strong> of{" "}
          {workflow.total.toLocaleString()} photos processed
        </span>
        <span>{workflow.percent}%</span>
      </div>
      <div
        className="progress-track"
        role="progressbar"
        aria-label={`Photos processed for ${event.name}`}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={workflow.percent}
      >
        <span style={{ width: `${workflow.percent}%` }} />
      </div>
      <div className="delivery-stage-details">
        {readiness.activeUploads > 0 ? (
          <span>{readiness.activeUploads} uploads in progress</span>
        ) : null}
        {readiness.activeJobs > 0 ? (
          <span>{readiness.activeJobs} processing jobs remaining</span>
        ) : null}
        {readiness.photosFailed > 0 ? (
          <Link className="text-link" to="/organization/processing">
            {readiness.photosFailed} photos need attention
          </Link>
        ) : null}
        {!workflow.total ? (
          <Link
            className="text-link"
            to={`/organization/uploads?event=${event.id}`}
          >
            Upload event photos <Icon name="arrow" size={14} />
          </Link>
        ) : null}
      </div>
      {admin ? (
        <div className="delivery-policy">
          <label className="delivery-auto-option">
            <input
              type="checkbox"
              checked={Boolean(event.autoSendGallery)}
              disabled={action.pending || expired}
              onChange={(change) => {
                action.clearError();
                if (change.target.checked) setConfirmation("enable");
                else apply("disable");
              }}
            />
            <span>
              <strong>Automatically send when processing finishes</strong>
              <small>
                {event.autoSendGallery
                  ? "Enabled for this event, including later uploads."
                  : "Off — an organization administrator approves gallery emails."}
              </small>
            </span>
          </label>
          <button
            type="button"
            className="btn primary"
            disabled={!workflow.canApprove || action.pending || expired}
            onClick={() => {
              action.clearError();
              setConfirmation("approve");
            }}
          >
            <Icon name="mail" size={16} /> Approve & send galleries
          </button>
        </div>
      ) : (
        <p className="delivery-stage-details">
          {event.autoSendGallery
            ? "Your administrator enabled automatic sending after processing."
            : "An organization administrator will approve gallery emails after processing."}
        </p>
      )}
      {notice ? (
        <p className="notice success" role="status">
          {notice}
        </p>
      ) : null}
      {action.error && !confirmation ? (
        <p className="notice error" role="alert">
          {action.error}
        </p>
      ) : null}
      <ConfirmAction
        open={Boolean(confirmation)}
        onClose={() => setConfirmation("")}
        pending={action.pending}
        error={action.error}
        title={
          confirmation === "enable"
            ? "Enable automatic gallery emails?"
            : "Approve gallery emails?"
        }
        description={
          confirmation === "enable"
            ? `For ${event.name}, gallery emails will be sent automatically once all uploads and face processing finish. If processing is already complete, sending can start immediately. This also applies to later uploads for this event.`
            : `Send private gallery emails for ${event.name} to participants with eligible matches. Already queued or sent galleries will not be sent again.`
        }
        confirmLabel={
          confirmation === "enable"
            ? "Enable automatic sending"
            : "Approve & send"
        }
        onConfirm={() => apply(confirmation)}
      />
    </section>
  );
}
