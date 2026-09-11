import { formatDateTime } from "../../lib/formatDate";
import SearchField from "../../components/SearchField";
import useListQuery from "../../hooks/useListQuery";
import PaginatedRegion from "../../components/PaginatedRegion";
import { useMemo, useState } from "react";
import useAsyncAction from "../../hooks/useAsyncAction";
import Badge from "../../components/Badge";
import Dropzone from "../../components/Dropzone";
import Icon from "../../components/Icon";
import Modal from "../../components/Modal";
import Select from "../../components/Select";
import StatCard from "../../components/StatCard";
import { usePlatform } from "../../context/PlatformContext";
import usePagination from "../../hooks/usePagination";
export default function Participants() {
  const {
    events,
    participants,
    validateParticipantImport,
    confirmParticipantImport,
  } = usePlatform();
  const action = useAsyncAction();
  const [eventId, setEventId] = useListQuery("event");
  const [query, setQuery] = useListQuery("search", "");
  const [open, setOpen] = useState(false);
  const [queued, setQueued] = useState(null);
  const [notice, setNotice] = useState("");
  const [preview, setPreview] = useState(null);
  const selectedEvent = eventId || events[0]?.id || "";
  const visible = useMemo(
    () =>
      participants.filter(
        (p) =>
          (!eventId || p.eventId === eventId) &&
          `${p.name} ${p.email}`.toLowerCase().includes(query.toLowerCase()),
      ),
    [eventId, participants, query],
  );
  const participantsTable = usePagination(visible, "Participant records");
  const verified = participants.filter(
    (p) => p.enrollment === "verified",
  ).length;
  const invited = participants.filter((p) => p.enrollment === "invited").length;
  async function runImport() {
    if (!queued || !selectedEvent) return;
    await action.run(async () => {
      if (!preview) {
        const result = await validateParticipantImport(selectedEvent, queued);
        setPreview(result);
        return;
      }
      const result = await confirmParticipantImport(selectedEvent, preview.id);
      setNotice(
        `${result.participants_created} participants imported and invitations queued`,
      );
      setQueued(null);
      setPreview(null);
      setOpen(false);
    });
  }
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Identity enrollment</p>
          <h1>Participants</h1>
          <p>Import attendees and track consent-based face enrollment.</p>
        </div>
        <button
          className="btn primary"
          disabled={!events.length}
          onClick={() => setOpen(true)}
        >
          <Icon name="upload" size={16} /> Import participants
        </button>
      </div>
      {notice ? (
        <div className="notice success" role="status">
          <Icon name="check" size={16} />
          {notice}
        </div>
      ) : null}
      <div className="stat-grid">
        <StatCard
          icon="students"
          label="Participants"
          value={participants.length}
          hint="Across all events"
        />
        <StatCard
          icon="mail"
          label="Awaiting enrollment"
          value={invited}
          hint="Secure invitations sent"
        />
        <StatCard
          icon="face"
          label="Faces submitted"
          value={verified}
          hint="Embeddings stored"
        />
        <StatCard
          icon="delivery"
          label="Gallery emails sent"
          value={participants.filter((p) => p.delivery === "delivered").length}
          hint="Expiring private links"
        />
      </div>
      <div className="toolbar">
        <Select
          value={eventId}
          onValueChange={(value) => {
            setEventId(value);
          }}
          ariaLabel="Filter by event"
          options={[
            { value: "", label: "All events" },
            ...events.map((event) => ({
              value: event.id,
              label: event.name,
            })),
          ]}
        />
        <SearchField
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
          }}
          label="Search name or email"
          placeholder="Search name or email"
        />
        <span className="result-count">{visible.length} participants</span>
      </div>
      <PaginatedRegion
        className="card table-wrap"
        pagination={participantsTable}
      >
        <table>
          <thead>
            <tr>
              <th>Participant</th>
              <th>Event</th>
              <th>Enrollment</th>
              <th className="numeric">Matches</th>
              <th>Delivery</th>
              <th>Imported</th>
            </tr>
          </thead>
          <tbody>
            {participantsTable.rows.map((p) => (
              <tr key={p.id}>
                <td>
                  <div className="table-identity">
                    <span className="person-avatar">
                      {p.name
                        .split(" ")
                        .map((x) => x[0])
                        .slice(0, 2)
                        .join("")}
                    </span>
                    <div>
                      <strong>{p.name}</strong>
                      <span>{p.email}</span>
                    </div>
                  </div>
                </td>
                <td>{p.event}</td>
                <td>
                  <Badge status={p.enrollment} />
                </td>
                <td className="numeric">{p.matches}</td>
                <td>
                  <Badge status={p.delivery} />
                </td>
                <td>{p.uploadedAt ? formatDateTime(p.uploadedAt) : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!visible.length ? (
          <p className="empty-note">No participants found.</p>
        ) : null}
      </PaginatedRegion>
      {action.error && !open ? (
        <p className="notice error" role="alert">
          {action.error}
        </p>
      ) : null}
      <Modal
        open={open}
        busy={action.pending}
        onClose={() => {
          setOpen(false);
          action.clearError();
        }}
        title="Import participants"
        description="CSV or Excel columns: Name, Email. Duplicates are validated before import."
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
              disabled={action.pending || !queued || !selectedEvent}
              onClick={runImport}
            >
              {action.pending
                ? "Processing…"
                : preview
                  ? "Confirm import"
                  : "Validate import"}
            </button>
          </>
        }
      >
        {action.error ? (
          <p className="notice error" role="alert">
            {action.error}
          </p>
        ) : null}
        <div className="form-grid single">
          <div className="field">
            <label htmlFor="participants-select-1">Event</label>
            <Select
              id="participants-select-1"
              value={selectedEvent}
              disabled={action.pending}
              onValueChange={(value) => {
                setEventId(value);
                setPreview(null);
                action.clearError();
              }}
              ariaLabel="Event"
              options={events.map((event) => ({
                value: event.id,
                label: event.name,
              }))}
            />
          </div>
          <Dropzone
            title="Add participant list"
            hint="CSV, XLS, XLSX or XLSM · Maximum 10 MB"
            maxFileBytes={10 * 1024 ** 2}
            value={queued ? [queued] : []}
            accept=".csv,.xls,.xlsx,.xlsm"
            multiple={false}
            disabled={action.pending}
            onFiles={(files) => {
              setQueued(files[0]);
              setPreview(null);
            }}
          />
          {queued ? (
            <div className="validation-summary">
              <Icon name="check" size={17} />
              <div>
                <strong>{queued.name}</strong>
                <p>Ready for server-side validation</p>
              </div>
            </div>
          ) : null}
          {preview ? (
            <div
              className={
                preview.invalid_rows ? "notice warning" : "notice success"
              }
            >
              {preview.valid_rows} valid · {preview.duplicate_rows} duplicate ·{" "}
              {preview.invalid_rows} invalid
              {preview.errors?.slice(0, 5).map((row) => (
                <p key={row.row}>
                  Row {row.row}: {row.errors.join(", ")}
                </p>
              ))}
            </div>
          ) : null}
        </div>
      </Modal>
    </div>
  );
}
