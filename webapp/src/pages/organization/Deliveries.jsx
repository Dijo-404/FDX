import { useState } from "react";
import { Link } from "react-router-dom";
import Select from "../../components/Select";
import EventDeliveryPanel from "../../components/EventDeliveryPanel";
import ConfirmAction from "../../components/ConfirmAction";
import useAsyncAction from "../../hooks/useAsyncAction";
import Badge from "../../components/Badge";
import Icon from "../../components/Icon";
import StatCard from "../../components/StatCard";
import { usePlatform } from "../../context/PlatformContext";
import { useAuth } from "../../context/AuthContext";
import useInfiniteScroll from "../../hooks/useInfiniteScroll";
import EmailOutbox from "./EmailOutbox";

export default function Deliveries() {
  const { user } = useAuth();
  const { events, deliveries, deliveryStats, sendDelivery } = usePlatform();
  const action = useAsyncAction();
  const [deliveryEventId, setDeliveryEventId] = useState("");
  const selectedEvent =
    events.find((event) => event.id === deliveryEventId) ??
    events.find(
      (event) => event.deliveryReadiness?.state === "awaiting_approval",
    ) ??
    events[0];
  const [selected, setSelected] = useState(null);
  const [notice, setNotice] = useState("");
  const stats = deliveryStats ?? {};
  const deliveriesTable = useInfiniteScroll(deliveries, "Gallery deliveries");
  async function send(row) {
    await action.run(async () => {
      await sendDelivery(row.participantId);
      setNotice(
        `Gallery email queued for ${row.participant}. Delivery status will update when the provider accepts it.`,
      );
      setSelected(null);
    });
  }
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Private galleries</p>
          <h2>Deliveries & email</h2>
          <p>
            Send private galleries and monitor their email delivery in one
            place.
          </p>
        </div>
      </div>
      {notice ? (
        <div className="notice success" role="status">
          <Icon name="check" size={16} />
          {notice}
        </div>
      ) : null}
      {selectedEvent ? (
        <>
          <div className="toolbar">
            <div className="field">
              <label>Event email approval</label>
              <Select
                ariaLabel="Event email approval"
                value={selectedEvent.id}
                onValueChange={setDeliveryEventId}
                options={events.map((event) => ({
                  value: event.id,
                  label: event.name,
                }))}
              />
            </div>
          </div>
          <EventDeliveryPanel
            key={selectedEvent.id}
            event={selectedEvent}
            compact
          />
        </>
      ) : null}
      <div className="stat-grid">
        <StatCard
          icon="delivery"
          label="Gallery emails sent"
          value={stats.delivered ?? 0}
          hint="Email provider accepted"
        />
        <StatCard
          icon="face"
          label="Ready to send"
          value={stats.ready ?? 0}
          hint="Galleries generated"
        />
        <StatCard
          icon="health"
          label="Failed"
          value={stats.failed ?? 0}
          hint="Retry available"
        />
        <StatCard
          icon="events"
          label="Total galleries"
          value={deliveries.length}
          hint="Event retention enforced"
        />
      </div>
      <div
        className="card table-wrap infinite-scroll"
        {...deliveriesTable.scrollProps}
      >
        <table>
          <thead>
            <tr>
              <th>Participant</th>
              <th>Event</th>
              <th>Photos</th>
              <th>Gallery expiry</th>
              <th>Status</th>
              <th>Sent</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {deliveriesTable.rows.map((row) => (
              <tr key={row.id}>
                <td>{row.participant}</td>
                <td>{row.event}</td>
                <td>{row.photos}</td>
                <td>
                  {row.expires
                    ? new Date(row.expires).toLocaleDateString()
                    : "—"}
                </td>
                <td>
                  <Badge status={row.status} />
                </td>
                <td>
                  {row.sentAt ? new Date(row.sentAt).toLocaleString() : "—"}
                </td>
                <td>
                  {["ready", "failed"].includes(row.status) &&
                  user?.role === "org_admin" ? (
                    <button
                      className="btn small"
                      disabled={
                        action.pending ||
                        !events.find((event) => event.id === row.eventId)
                          ?.deliveryReadiness?.ready
                      }
                      onClick={() => {
                        action.clearError();
                        setSelected(row);
                      }}
                    >
                      {row.status === "failed"
                        ? "Retry gallery"
                        : "Send gallery"}
                    </button>
                  ) : (
                    <span>
                      {row.status === "delivered"
                        ? "Sent"
                        : row.status === "ready"
                          ? "Awaiting approval"
                          : row.status === "expired"
                            ? "Expired"
                            : "—"}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!deliveries.length ? (
          <p className="empty-note">
            Galleries appear after participants enroll and matching photos
            finish processing.{" "}
            <Link to="/organization/events">View events</Link>
          </p>
        ) : null}
      </div>
      {user?.role === "org_admin" ? <EmailOutbox embedded /> : null}
      <ConfirmAction
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        title="Send this private gallery?"
        description={`Email ${selected?.participant ?? "this participant"} a secure link to their gallery. All event photo processing must be complete.`}
        confirmLabel="Send gallery"
        onConfirm={() => send(selected)}
        pending={action.pending}
        error={action.error}
      />
    </div>
  );
}
