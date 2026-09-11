import SearchField from "../../components/SearchField";
import PaginatedRegion from "../../components/PaginatedRegion";
import usePagination from "../../hooks/usePagination";
import useListQuery from "../../hooks/useListQuery";
import { useState } from "react";
import { Link } from "react-router-dom";
import { localDate, retentionExpiry } from "../../lib/eventDates";
import { eventWorkflow } from "../../lib/eventWorkflow";
import useAsyncAction from "../../hooks/useAsyncAction";
import Badge from "../../components/Badge";
import Icon from "../../components/Icon";
import Modal from "../../components/Modal";
import { usePlatform } from "../../context/PlatformContext";
import { useAuth } from "../../context/AuthContext";
import "./Events.css";

const isoDate = localDate;
const eventDefaults = () => {
  const eventDate = new Date();
  const expiry = new Date(eventDate);
  expiry.setDate(expiry.getDate() + 90);
  return {
    name: "",
    description: "",
    date: isoDate(eventDate),
    location: "",
    retentionDays: 90,
    expiresAt: isoDate(expiry),
  };
};

export default function Events() {
  const { events, addEvent } = usePlatform();
  const { user } = useAuth();
  const action = useAsyncAction();
  const [query, setQuery] = useListQuery("search");
  const visible = events.filter((item) =>
    `${item.name} ${item.organization ?? ""} ${item.location ?? ""}`
      .toLowerCase()
      .includes(query.toLowerCase()),
  );
  const collection = usePagination(visible, "organization events");
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(eventDefaults);
  async function submit(event) {
    event.preventDefault();
    await action.run(async () => {
      await addEvent(form);
      setOpen(false);
      setForm(eventDefaults());
    });
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Event workspace</p>
          <h1>Events</h1>
          <p>
            Create an event, enroll participants, process photos and deliver
            private galleries.
          </p>
        </div>
        {user?.role === "org_admin" ? (
          <button className="btn primary" onClick={() => setOpen(true)}>
            <Icon name="plus" size={16} /> Create event
          </button>
        ) : null}
      </div>
      <div className="toolbar">
        <SearchField
          label="Search events"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search events"
        />
      </div>
      <div className="workflow-strip">
        {[
          "Create event",
          "Participants",
          "Event photos",
          "Face processing",
          "Approve & deliver",
        ].map((step, index) => (
          <div key={step}>
            <span>{index + 1}</span>
            <p>{step}</p>
            {index < 4 ? <Icon name="arrow" size={15} /> : null}
          </div>
        ))}
      </div>
      <PaginatedRegion pagination={collection} className="events-grid">
        {collection.rows.map((event) => {
          const workflow = eventWorkflow(event);
          const progress = workflow.percent;
          return (
            <article className="card event-card modern" key={event.id}>
              <div className="event-card-head">
                <div className="date-tile">
                  <strong>
                    {new Date(`${event.date}T00:00:00`).getDate()}
                  </strong>
                  <span>
                    {new Date(`${event.date}T00:00:00`).toLocaleString("en", {
                      month: "short",
                    })}
                  </span>
                </div>
                <Badge status={workflow.state}>{workflow.label}</Badge>
              </div>
              <div className="event-card-summary">
                <h3>{event.name}</h3>
                <p className="event-date">{event.location}</p>
              </div>
              <div className="event-progress">
                <div>
                  <span>
                    {workflow.completed} / {workflow.total} photos processed
                  </span>
                  <strong>{progress}%</strong>
                </div>
                <div className="progress-track">
                  <span style={{ width: `${progress}%` }} />
                </div>
              </div>
              <div className="event-stats">
                <div>
                  <p className="detail-stat-label">Photos</p>
                  <p className="detail-stat-value">
                    {event.photos.toLocaleString()}
                  </p>
                </div>
                <div>
                  <p className="detail-stat-label">Participants</p>
                  <p className="detail-stat-value">{event.participants}</p>
                </div>
                <div>
                  <p className="detail-stat-label">Matched</p>
                  <p className="detail-stat-value">{event.matched}</p>
                </div>
              </div>
              <footer>
                <span>Expires {event.expiresAt}</span>
                <Link
                  className="btn ghost small"
                  to={`/organization/events/${event.id}`}
                >
                  Open event <Icon name="arrow" size={14} />
                </Link>
              </footer>
            </article>
          );
        })}
        {!events.length ? (
          <div className="card page-state">
            <strong>{query ? "No matching events" : "No events yet"}</strong>
            <p>
              {query
                ? "Try another search or clear the search field."
                : "Create an event to organize photos and participant galleries."}
            </p>
            {user?.role === "org_admin" ? (
              <button className="btn primary" onClick={() => setOpen(true)}>
                Create your first event
              </button>
            ) : null}
          </div>
        ) : null}
      </PaginatedRegion>
      <Modal
        open={open}
        busy={action.pending}
        onClose={() => {
          setOpen(false);
          action.clearError();
        }}
        title="Create event"
        description="Create your event, then add participants and upload photos. Gallery emails wait for your approval by default."
        footer={
          <>
            <button
              className="btn"
              disabled={action.pending}
              onClick={() => setOpen(false)}
            >
              Cancel
            </button>
            <button
              className="btn primary"
              disabled={action.pending}
              form="event-form"
            >
              {action.pending ? "Creating…" : "Create event"}
            </button>
          </>
        }
      >
        {action.error ? (
          <p className="notice error" role="alert">
            {action.error}
          </p>
        ) : null}
        <form id="event-form" className="form-grid" onSubmit={submit}>
          <div className="field full">
            <label htmlFor="events-field-1">Event name</label>
            <input
              id="events-field-1"
              required
              value={form.name}
              onChange={(event) =>
                setForm({ ...form, name: event.target.value })
              }
              placeholder="e.g. GDG DevFest 2026"
            />
          </div>
          <div className="field full">
            <label htmlFor="events-field-2">Description</label>
            <textarea
              id="events-field-2"
              rows="3"
              value={form.description}
              onChange={(event) =>
                setForm({ ...form, description: event.target.value })
              }
            />
          </div>
          <div className="field">
            <label htmlFor="events-field-3">Date</label>
            <input
              id="events-field-3"
              type="date"
              required
              value={form.date}
              onChange={(event) =>
                setForm({
                  ...form,
                  date: event.target.value,
                  expiresAt: retentionExpiry(
                    event.target.value,
                    form.retentionDays,
                  ),
                })
              }
            />
          </div>
          <div className="field">
            <label htmlFor="events-field-4">Location</label>
            <input
              id="events-field-4"
              required
              value={form.location}
              onChange={(event) =>
                setForm({ ...form, location: event.target.value })
              }
            />
          </div>
          <div className="field">
            <label htmlFor="events-field-5">Retention period (days)</label>
            <input
              id="events-field-5"
              type="number"
              min="1"
              max="3650"
              required
              value={form.retentionDays}
              onChange={(event) =>
                setForm({
                  ...form,
                  retentionDays: Number(event.target.value),
                  expiresAt: retentionExpiry(
                    form.date,
                    Number(event.target.value),
                  ),
                })
              }
            />
          </div>
          <div className="field">
            <label htmlFor="events-field-6">Data expiry</label>
            <input
              id="events-field-6"
              type="date"
              min={form.date}
              value={form.expiresAt}
              onChange={(event) =>
                setForm({ ...form, expiresAt: event.target.value })
              }
            />
          </div>
        </form>
      </Modal>
    </div>
  );
}
