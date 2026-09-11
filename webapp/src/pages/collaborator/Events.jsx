import SearchField from "../../components/SearchField";
import PaginatedRegion from "../../components/PaginatedRegion";
import usePagination from "../../hooks/usePagination";
import useListQuery from "../../hooks/useListQuery";
import { localDate } from "../../lib/eventDates";
import useAsyncAction from "../../hooks/useAsyncAction";
import { useState } from "react";
import Badge from "../../components/Badge";
import Icon from "../../components/Icon";
import Modal from "../../components/Modal";
import Select from "../../components/Select";
import { usePlatform } from "../../context/PlatformContext";

const today = localDate;
const emptyForm = () => ({
  organizationId: "",
  name: "",
  description: "",
  date: today(),
  location: "",
});

export default function CollaboratorEvents() {
  const action = useAsyncAction();
  const { organizations, events, addCollaboratorEvent } = usePlatform();
  const [query, setQuery] = useListQuery("search");
  const visible = events.filter((item) =>
    `${item.name} ${item.organization ?? ""} ${item.location ?? ""}`
      .toLowerCase()
      .includes(query.toLowerCase()),
  );
  const collection = usePagination(visible, "collaborator events");
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(emptyForm);
  const [notice, setNotice] = useState("");
  const selectedOrganizationId =
    form.organizationId || organizations[0]?.id || "";

  async function submit(event) {
    event.preventDefault();
    await action.run(async () => {
      const created = await addCollaboratorEvent({
        ...form,
        organizationId: selectedOrganizationId,
      });
      setNotice(`${created.name} was created for ${created.organization}.`);
      setForm(emptyForm());
      setOpen(false);
    });
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Metadata only</p>
          <h1>Events</h1>
          <p>
            Create event records without access to participant or media data.
          </p>
        </div>
        <button
          className="btn primary"
          disabled={!organizations.length}
          onClick={() => setOpen(true)}
        >
          <Icon name="plus" size={16} /> Create event
        </button>
      </div>

      {notice ? (
        <div className="notice success" role="status">
          <Icon name="check" size={16} />
          {notice}
        </div>
      ) : null}

      <div className="toolbar">
        <SearchField
          label="Search events"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search events"
        />
      </div>
      <section className="card section">
        <div className="section-head">
          <div>
            <h3>Events you created</h3>
            <p>
              No participants, photos, matches, or processing data is shown.
            </p>
          </div>
        </div>
        <PaginatedRegion pagination={collection}>
          <table>
            <thead>
              <tr>
                <th>Event</th>
                <th>Organization</th>
                <th>Date</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {collection.rows.map((item) => (
                <tr key={item.id}>
                  <td>{item.name}</td>
                  <td>{item.organization}</td>
                  <td>{item.date}</td>
                  <td>
                    <Badge status={item.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!events.length ? (
            <p className="empty-note">Create your first event.</p>
          ) : null}
        </PaginatedRegion>
      </section>

      <Modal
        open={open}
        busy={action.pending}
        onClose={() => {
          setOpen(false);
          action.clearError();
        }}
        title="Create event"
        description="The organization’s default retention policy is applied automatically."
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
              form="collaborator-event-form"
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
        <form
          id="collaborator-event-form"
          className="form-grid"
          onSubmit={submit}
        >
          <div className="field full">
            <label htmlFor="events-select-1">Organization</label>
            <Select
              id="events-select-1"
              value={selectedOrganizationId}
              onValueChange={(value) =>
                setForm({ ...form, organizationId: value })
              }
              ariaLabel="Organization"
              options={organizations.map((organization) => ({
                value: organization.id,
                label: organization.name,
              }))}
            />
          </div>
          <div className="field full">
            <label htmlFor="events-field-1">Event name</label>
            <input
              id="events-field-1"
              required
              value={form.name}
              onChange={(event) =>
                setForm({ ...form, name: event.target.value })
              }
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
              required
              type="date"
              value={form.date}
              onChange={(event) =>
                setForm({ ...form, date: event.target.value })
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
        </form>
      </Modal>
    </div>
  );
}
