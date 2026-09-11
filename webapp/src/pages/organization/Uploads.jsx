import { formatDateTime } from "../../lib/formatDate";
import useListQuery from "../../hooks/useListQuery";
import PaginatedRegion from "../../components/PaginatedRegion";
import { useState } from "react";
import { Link } from "react-router-dom";
import EventDeliveryPanel from "../../components/EventDeliveryPanel";
import Badge from "../../components/Badge";
import Dropzone from "../../components/Dropzone";
import Icon from "../../components/Icon";
import Select from "../../components/Select";
import { usePlatform } from "../../context/PlatformContext";
import usePagination from "../../hooks/usePagination";

const size = (value) =>
  value > 1024 ** 3
    ? `${(value / 1024 ** 3).toFixed(2)} GB`
    : `${(value / 1024 ** 2).toFixed(1)} MB`;

const savedSize = (value) =>
  value >= 1024 ** 2
    ? `${(value / 1024 ** 2).toFixed(1)} MB`
    : `${Math.round(value / 1024)} KB`;

const supportedImage = (file) => /\.(jpe?g|png|webp)$/i.test(file.name);
const supportedBatchFile = (file) =>
  supportedImage(file) || /\.zip$/i.test(file.name);

export default function Uploads() {
  const { events, uploads, uploadTotal, uploadPhotos } = usePlatform();
  const [eventId, setEventId] = useListQuery("event");
  const [files, setFiles] = useState([]);
  const [selectionNotice, setSelectionNotice] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [progress, setProgress] = useState(null);
  const [isUploading, setIsUploading] = useState(false);
  const eligibleEvents = events.filter((event) => event.status !== "expired");
  const selectedEvent =
    eligibleEvents.find((event) => event.id === eventId) ?? eligibleEvents[0];
  const selected = selectedEvent?.id || "";
  const uploadsTable = usePagination(uploads, "Recent upload records");

  async function start() {
    if (!selected || !files.length || isUploading) return;
    setIsUploading(true);
    setError("");
    setStatus("");
    try {
      const result = await uploadPhotos(selected, files, setProgress);
      setStatus(
        `${result.uploaded.length} photos uploaded · Processing continues in the background · ${result.skipped.length} skipped${result.optimization?.bytesSaved ? ` · ${savedSize(result.optimization.bytesSaved)} saved client-side` : ""}`,
      );
      setFiles([]);
      setSelectionNotice("");
    } catch (uploadError) {
      setError(
        `Upload failed: ${uploadError.message || "The upload could not be completed."}`,
      );
    } finally {
      setIsUploading(false);
    }
  }

  function selectFiles(nextFiles) {
    const accepted = nextFiles.filter(
      (file) => file.size > 0 && supportedBatchFile(file),
    );
    const ignored = nextFiles.length - accepted.length;
    setFiles(accepted);
    setStatus("");
    setError(
      accepted.length
        ? ""
        : "No supported, non-empty image files were found in that selection.",
    );
    setSelectionNotice(
      ignored
        ? `${ignored} unsupported or empty ${ignored === 1 ? "file was" : "files were"} ignored.`
        : "",
    );
    setProgress(null);
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Object storage</p>
          <h1>Event photo uploads</h1>
          <p>
            Add event photos, follow face processing, then approve private
            gallery emails.
          </p>
        </div>
      </div>
      <div className="upload-layout">
        <section className="card section">
          <div className="section-head">
            <div>
              <h3>Upload event photos</h3>
              <p>
                Photos are optimized before upload. You can follow processing
                and manage email approval below.
              </p>
            </div>
          </div>
          <div className="field">
            <label htmlFor="uploads-select-1">Destination event</label>
            <Select
              id="uploads-select-1"
              value={selected}
              onValueChange={setEventId}
              disabled={!eligibleEvents.length || isUploading}
              ariaLabel="Destination event"
              options={
                eligibleEvents.length
                  ? eligibleEvents.map((event) => ({
                      value: event.id,
                      label: event.name,
                    }))
                  : [{ value: "no-events", label: "Create an event first" }]
              }
            />
          </div>
          {!eligibleEvents.length ? (
            <p className="notice warning">
              Create an active event before uploading photos.{" "}
              <Link to="/organization/events">Go to events</Link>
            </p>
          ) : null}
          <Dropzone
            title="Drop photos, a folder, or a ZIP here"
            hint="JPG, PNG, WebP, and ZIP · You can add more than one selection"
            accept="image/jpeg,image/png,image/webp,.zip,application/zip"
            allowDirectory
            disabled={isUploading || !selected}
            value={files}
            onFiles={selectFiles}
          />
          {files.length ? (
            <div
              className={`notice ${isUploading ? "upload-active" : "success"}`}
            >
              <Icon name="check" size={16} />
              <span>
                {isUploading
                  ? progress?.message || "Starting upload…"
                  : `${files.length} ${files.length === 1 ? "file" : "files"} ready`}
              </span>
              <button
                className="btn primary small"
                disabled={!selected || isUploading}
                onClick={start}
              >
                {isUploading ? `${progress?.percent ?? 0}%` : "Start upload"}
              </button>
            </div>
          ) : null}
          {isUploading ? (
            <div className="upload-progress" aria-live="polite">
              <div
                className="upload-progress-bar"
                role="progressbar"
                aria-label="Photo upload progress"
                aria-valuemin="0"
                aria-valuemax="100"
                aria-valuenow={progress?.percent ?? 0}
              >
                <span style={{ width: `${progress?.percent ?? 0}%` }} />
              </div>
              <small>Keep this page open until the upload completes.</small>
            </div>
          ) : null}
          {status ? (
            <div className="notice success" role="status">
              <Icon name="check" size={16} />
              {status}
            </div>
          ) : null}
          {selectionNotice ? (
            <div className="notice warning" role="status">
              {selectionNotice}
            </div>
          ) : null}
          {error ? (
            <div className="notice error" role="alert">
              <span>{error}</span>
              {files.length ? (
                <button className="btn small" onClick={start}>
                  Try again
                </button>
              ) : null}
            </div>
          ) : null}
        </section>
        <aside className="card section upload-guidance">
          <div>
            <span className="step-number">01</span>
            <h3>Choose an event</h3>
            <p>Choose the event these photos belong to.</p>
          </div>
          <div>
            <span className="step-number">02</span>
            <h3>Store optimized photos</h3>
            <p>Keep this page open until every selected file has uploaded.</p>
          </div>
          <div>
            <span className="step-number">03</span>
            <h3>Process securely</h3>
            <p>All photos are processed before gallery emails can be sent.</p>
          </div>
        </aside>
      </div>
      {selectedEvent ? (
        <EventDeliveryPanel key={selectedEvent.id} event={selectedEvent} />
      ) : null}
      <section className="card section">
        <div className="section-head">
          <div>
            <h3>Recent uploads</h3>
            <p>
              Showing the latest {uploads.length.toLocaleString()} of{" "}
              {(uploadTotal ?? uploads.length).toLocaleString()} uploaded photos
            </p>
          </div>
        </div>
        <PaginatedRegion className="table-wrap" pagination={uploadsTable}>
          <table>
            <thead>
              <tr>
                <th>Photo</th>
                <th>Event</th>
                <th className="numeric">Size</th>
                <th>Uploaded</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {uploadsTable.rows.map((row) => (
                <tr key={row.id}>
                  <td>{row.filename}</td>
                  <td>{row.event}</td>
                  <td className="numeric">{size(row.sizeBytes)}</td>
                  <td>{formatDateTime(row.uploadedAt)}</td>
                  <td>
                    <Badge status={row.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!uploads.length ? (
            <p className="empty-note">No photos uploaded yet.</p>
          ) : null}
        </PaginatedRegion>
      </section>
    </div>
  );
}
