import { useCallback, useEffect, useRef, useState } from "react";
import * as Popover from "@radix-ui/react-popover";
import { useParams } from "react-router-dom";
import PageState from "../../components/PageState";
import Icon from "../../components/Icon";
import ResilientImage from "../../components/ResilientImage";
import { api } from "../../lib/api";
import {
  absoluteExportUrl,
  exportProviderUrl,
  exportShareContent,
} from "../../lib/exportShare";

const EXPORT_OPTIONS = [
  {
    id: "download",
    label: "Download",
    description: "Save to this device",
    icon: "download",
  },
  {
    id: "whatsapp",
    label: "WhatsApp",
    description: "Send in a chat",
    icon: "share",
  },
  {
    id: "email",
    label: "Email",
    description: "Use your default mail app",
    icon: "mail",
  },
  {
    id: "outlook",
    label: "Outlook",
    description: "Compose in Outlook on the web",
    icon: "mail",
  },
];

export default function Gallery() {
  const { token } = useParams();
  const exportAbort = useRef(null);
  const [data, setData] = useState(null);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [exportJob, setExportJob] = useState(null);
  const [exportOpen, setExportOpen] = useState(false);
  const [activeExport, setActiveExport] = useState("");
  const [selectedIds, setSelectedIds] = useState(() => new Set());

  useEffect(() => {
    const controller = new AbortController();
    setData(null);
    setLoadError("");
    setExportJob(null);
    setActiveExport("");
    api(`/v2/public/gallery/${token}`, { signal: controller.signal })
      .then((response) => {
        setData(response.data);
        setSelectedIds(new Set());
      })
      .catch((requestError) => {
        if (!controller.signal.aborted) setLoadError(requestError.message);
      });
    return () => {
      controller.abort();
      exportAbort.current?.abort();
    };
  }, [token]);

  const pollExport = useCallback(
    async (exportId, signal) => {
      for (let attempt = 0; attempt < 60; attempt += 1) {
        const response = await api(
          `/v2/public/gallery/${token}/exports/${exportId}`,
          { signal },
        );
        setExportJob(response.data);
        if (response.data.status === "READY") return response.data;
        if (["FAILED", "EXPIRED"].includes(response.data.status))
          throw new Error(response.data.error || "Gallery export failed");
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      throw new Error(
        "Gallery export is still being prepared. Please try again shortly.",
      );
    },
    [token],
  );

  async function prepareSelectedExport(signal) {
    const selectedPhotos = data.photos.filter((photo) =>
      selectedIds.has(photo.id),
    );
    if (!selectedPhotos.length) return null;
    if (selectedPhotos.length === 1) {
      const response = await api(`/v2/public/gallery/${token}/download-url`, {
        method: "POST",
        body: JSON.stringify({ media_id: selectedPhotos[0].id }),
        signal,
      });
      return {
        photoCount: 1,
        url: absoluteExportUrl(response.data.url, window.location.origin),
      };
    }

    const response = await api(`/v2/public/gallery/${token}/exports`, {
      method: "POST",
      signal,
      body: JSON.stringify({
        media_ids: selectedPhotos.map((photo) => photo.id),
      }),
    });
    setExportJob(response.data);
    const ready = await pollExport(response.data.export_id, signal);
    return {
      photoCount: selectedPhotos.length,
      url: absoluteExportUrl(ready.download_url, window.location.origin),
    };
  }

  async function exportSelected(provider) {
    if (activeExport || !selectedIds.size) return;
    exportAbort.current = new AbortController();
    setExportOpen(false);
    setActiveExport(provider);
    setActionError("");

    const providerWindow = ["whatsapp", "outlook"].includes(provider)
      ? window.open("about:blank", "_blank")
      : null;
    if (providerWindow) providerWindow.opener = null;

    try {
      const prepared = await prepareSelectedExport(exportAbort.current.signal);
      if (!prepared) {
        providerWindow?.close();
        return;
      }
      if (provider === "download") {
        window.location.assign(prepared.url);
        return;
      }

      const content = exportShareContent({
        eventName: data.event_name,
        photoCount: prepared.photoCount,
        url: prepared.url,
      });
      const providerUrl = exportProviderUrl(provider, content);

      if (provider === "email") {
        window.location.assign(providerUrl);
      } else if (providerWindow) {
        providerWindow.location.replace(providerUrl);
      } else {
        throw new Error(
          `Your browser blocked ${provider === "whatsapp" ? "WhatsApp" : "Outlook"}. Allow pop-ups and try again.`,
        );
      }
    } catch (requestError) {
      providerWindow?.close();
      setExportJob(null);
      if (requestError.name !== "AbortError")
        setActionError(requestError.message);
    } finally {
      setActiveExport("");
    }
  }

  async function downloadPhoto(photo) {
    try {
      setActionError("");
      const response = await api(`/v2/public/gallery/${token}/download-url`, {
        method: "POST",
        body: JSON.stringify({ media_id: photo.id }),
      });
      window.location.assign(response.data.url);
    } catch (requestError) {
      setActionError(requestError.message);
    }
  }

  function togglePhoto(photoId) {
    setExportJob(null);
    setSelectedIds((current) => {
      const next = new Set(current);
      if (next.has(photoId)) next.delete(photoId);
      else next.add(photoId);
      return next;
    });
  }

  function toggleAll() {
    setExportJob(null);
    setSelectedIds((current) =>
      current.size === data.photos.length
        ? new Set()
        : new Set(data.photos.map((photo) => photo.id)),
    );
  }

  const exportInProgress =
    Boolean(activeExport) ||
    ["QUEUED", "PROCESSING"].includes(exportJob?.status);
  const allSelected = Boolean(
    data?.photos.length && selectedIds.size === data.photos.length,
  );
  const someSelected = selectedIds.size > 0 && !allSelected;

  return (
    <div className="gallery-page">
      <header className="gallery-header">
        <span className="login-mark">FDX</span>
        <div>
          <p className="eyebrow">Private gallery</p>
          <h1>{data?.event_name ?? "Your event photos"}</h1>
          <p>{data ? data.organization_name : "Loading securely…"}</p>
        </div>
      </header>
      {!data && !loadError ? <PageState loading /> : null}
      {loadError ? (
        <p className="login-error" role="alert">
          {loadError}
        </p>
      ) : null}
      {data ? (
        <>
          <div className="gallery-toolbar">
            <div>
              {data.photos.length ? (
                <label className="gallery-select-all">
                  <input
                    type="checkbox"
                    checked={allSelected}
                    ref={(input) => {
                      if (input) input.indeterminate = someSelected;
                    }}
                    onChange={toggleAll}
                  />
                  Select all photos
                </label>
              ) : null}
              <span>
                {selectedIds.size
                  ? `${selectedIds.size} of ${data.photos.length} selected`
                  : `${data.photos.length} matched photos`}
              </span>
              <span>
                Expires {new Date(data.expires_at).toLocaleDateString()}
              </span>
            </div>
            {data.photos.length ? (
              <div className="gallery-actions">
                <Popover.Root open={exportOpen} onOpenChange={setExportOpen}>
                  <Popover.Trigger asChild>
                    <button
                      type="button"
                      className="btn primary"
                      disabled={!selectedIds.size || exportInProgress}
                      aria-label={`Export ${selectedIds.size} selected photos`}
                    >
                      <Icon name="share" size={16} />
                      {exportInProgress
                        ? "Preparing export…"
                        : `Export selected (${selectedIds.size})`}
                      <Icon name="chevron" size={14} />
                    </button>
                  </Popover.Trigger>
                  <Popover.Portal>
                    <Popover.Content
                      className="export-popover"
                      align="end"
                      sideOffset={8}
                      collisionPadding={16}
                    >
                      <div className="export-popover-heading">
                        <strong>Export photos</strong>
                        <span>Choose where to send your selection</span>
                      </div>
                      <div className="export-options">
                        {EXPORT_OPTIONS.map((option) => (
                          <button
                            key={option.id}
                            type="button"
                            className="export-option"
                            onClick={() => exportSelected(option.id)}
                          >
                            <span
                              className={`export-option-icon ${option.id}`}
                              aria-hidden="true"
                            >
                              <Icon name={option.icon} size={18} />
                            </span>
                            <span>
                              <strong>{option.label}</strong>
                              <small>{option.description}</small>
                            </span>
                          </button>
                        ))}
                      </div>
                      <p className="export-expiry-note">
                        Shared links are temporary and expire automatically.
                      </p>
                      <Popover.Arrow className="export-popover-arrow" />
                    </Popover.Content>
                  </Popover.Portal>
                </Popover.Root>
                {actionError ? (
                  <span className="gallery-action-error" role="alert">
                    {actionError}
                  </span>
                ) : null}
              </div>
            ) : null}
          </div>
          <main className="photo-gallery">
            {data.photos.map((photo) => (
              <figure
                key={photo.id}
                className={selectedIds.has(photo.id) ? "selected" : undefined}
              >
                <label
                  className={`photo-select${selectedIds.has(photo.id) ? " selected" : ""}`}
                >
                  <input
                    type="checkbox"
                    checked={selectedIds.has(photo.id)}
                    onChange={() => togglePhoto(photo.id)}
                    aria-label={`Select ${photo.filename}`}
                  />
                  {selectedIds.has(photo.id) ? (
                    <Icon name="check" size={16} />
                  ) : null}
                </label>
                <ResilientImage
                  src={photo.thumbnail_url}
                  alt={photo.filename}
                  loading="lazy"
                />
                <figcaption>
                  {photo.filename}
                  <button
                    className="link-button"
                    onClick={() => downloadPhoto(photo)}
                  >
                    <Icon name="download" size={16} /> Download
                  </button>
                </figcaption>
              </figure>
            ))}
          </main>
          {!data.photos.length ? (
            <div className="page-state card">
              No approved photos are available.
            </div>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
