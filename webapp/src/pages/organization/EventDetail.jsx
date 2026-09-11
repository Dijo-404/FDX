import { formatDateTime } from "../../lib/formatDate";
import PaginatedRegion from "../../components/PaginatedRegion";
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import ConfirmAction from "../../components/ConfirmAction";
import EventDeliveryPanel from "../../components/EventDeliveryPanel";
import Badge from "../../components/Badge";
import Icon from "../../components/Icon";
import PageState from "../../components/PageState";
import StatCard from "../../components/StatCard";
import { useAuth } from "../../context/AuthContext";
import { usePlatform } from "../../context/PlatformContext";
import usePagination from "../../hooks/usePagination";
import { api } from "../../lib/api";

export default function EventDetail() {
  const { eventId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const { deleteEvent } = usePlatform();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const participantsTable = usePagination(
    data?.participantsList ?? [],
    "Recent event participants",
  );
  const load = useCallback(async () => {
    const result = await api(`/organization/events/${eventId}`);
    setData(result);
    setError("");
  }, [eventId]);
  useEffect(() => {
    let disposed = false;
    let active = false;
    setData(null);
    setError("");
    const fetchEvent = async () => {
      if (active || document.visibilityState === "hidden") return;
      active = true;
      try {
        const result = await api(`/organization/events/${eventId}`);
        if (!disposed) {
          setData(result);
          setError("");
        }
      } catch (requestError) {
        if (!disposed) setError(requestError.message);
      } finally {
        active = false;
      }
    };
    fetchEvent();
    const timer = window.setInterval(fetchEvent, 5000);
    document.addEventListener("visibilitychange", fetchEvent);
    return () => {
      disposed = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", fetchEvent);
    };
  }, [eventId]);
  async function remove() {
    setDeleting(true);
    try {
      await deleteEvent(eventId);
      navigate("/organization/events", { replace: true });
    } catch (requestError) {
      setDeleteError(requestError.message);
      setDeleting(false);
    }
  }
  return (
    <div className="page">
      <PageState
        loading={!data && !error}
        error={!data ? error : ""}
        onRetry={() =>
          load().catch((requestError) => setError(requestError.message))
        }
      >
        {data && error ? (
          <p className="notice error" role="alert">
            Live update failed: {error}
          </p>
        ) : null}
        {data ? (
          <>
            <div className="page-head">
              <div>
                <p className="eyebrow">Event results</p>
                <h1>{data.name}</h1>
                <p>
                  {data.location || "No location"} ·{" "}
                  {new Date(`${data.date}T00:00:00`).toLocaleDateString()} ·
                  expires {data.expiresAt}
                </p>
              </div>
              <div className="row-actions">
                <Badge status={data.status} />
                {user?.role === "org_admin" ? (
                  <button
                    className="btn danger"
                    disabled={deleting}
                    onClick={() => {
                      setDeleteError("");
                      setConfirmDelete(true);
                    }}
                  >
                    <Icon name="close" size={15} />
                    {deleting ? "Deleting…" : "Delete event"}
                  </button>
                ) : null}
              </div>
            </div>
            <div className="stat-grid">
              <StatCard
                icon="face"
                label="Photos"
                value={data.photos}
                hint={`${data.facesDetected} faces detected`}
              />
              <StatCard
                icon="students"
                label="Participants"
                value={data.participants}
                hint={`${data.enrolled} enrolled`}
              />
              <StatCard
                icon="check"
                label="Matched"
                value={data.matched}
                hint={`${data.matchCounts.high ?? 0} high confidence`}
              />
              <StatCard
                icon="delivery"
                label="Gallery emails sent"
                value={data.delivered}
                hint={`${data.deliveryCounts.ready ?? 0} ready`}
              />
            </div>
            <EventDeliveryPanel event={data} onUpdated={load} />
            <div className="two-col">
              <section className="card section">
                <div className="section-head">
                  <div>
                    <h3>Recent participants</h3>
                    <p>Enrollment, matching and delivery state</p>
                  </div>
                  <Link
                    to={`/organization/participants?event=${eventId}`}
                    className="text-link"
                  >
                    Manage all
                  </Link>
                </div>
                <PaginatedRegion
                  className="table-wrap"
                  pagination={participantsTable}
                >
                  <table>
                    <thead>
                      <tr>
                        <th>Participant</th>
                        <th>Enrollment</th>
                        <th>Matches</th>
                        <th>Delivery</th>
                      </tr>
                    </thead>
                    <tbody>
                      {participantsTable.rows.map((participant) => (
                        <tr key={participant.id}>
                          <td>
                            <div className="table-identity">
                              <div>
                                <strong>{participant.name}</strong>
                                <span>{participant.email}</span>
                              </div>
                            </div>
                          </td>
                          <td>
                            <Badge status={participant.enrollment} />
                          </td>
                          <td>{participant.matches}</td>
                          <td>
                            <Badge status={participant.delivery} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {!data.participantsList.length ? (
                    <p className="empty-note">
                      Add participants to invite them to enroll for this event.
                    </p>
                  ) : null}
                </PaginatedRegion>
              </section>
              <section className="card section">
                <div className="section-head">
                  <div>
                    <h3>Recent photos</h3>
                    <p>Object storage and ML processing state</p>
                  </div>
                  <Link
                    to={`/organization/uploads?event=${eventId}`}
                    className="text-link"
                  >
                    Upload more
                  </Link>
                </div>
                <div className="service-list">
                  {data.photosList.map((photo) => (
                    <div className="job-row" key={photo.id}>
                      <div>
                        <strong>{photo.filename}</strong>
                        <span>{formatDateTime(photo.uploadedAt)}</span>
                      </div>
                      <Badge status={photo.status} />
                    </div>
                  ))}
                  {!data.photosList.length ? (
                    <p className="empty-note">No photos uploaded.</p>
                  ) : null}
                </div>
              </section>
            </div>
          </>
        ) : null}
      </PageState>
      <ConfirmAction
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        title="Delete this event permanently?"
        description="This removes every event photo, face embedding, participant match, and private gallery. This cannot be undone."
        confirmLabel="Delete event"
        onConfirm={remove}
        pending={deleting}
        error={deleteError}
        danger
      />
    </div>
  );
}
