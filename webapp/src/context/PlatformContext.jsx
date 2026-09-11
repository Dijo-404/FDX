/* oxlint-disable react/only-export-components -- Provider and hook form one public context API. */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useLocation } from "react-router-dom";
import { api, directUpload, directUploadPart } from "../lib/api";
import {
  EVENT_PHOTO_OPTIONS,
  optimizeImagesForFaceDetection,
} from "../lib/imageOptimization";
import { useAuth } from "./AuthContext";

const PlatformContext = createContext(null);
const uuid = () => crypto.randomUUID();

async function checksum(file) {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    await file.arrayBuffer(),
  );
  return Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
}

function imageContentType(file) {
  if (["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
    return file.type;
  }
  const extension = file.name.toLowerCase().split(".").pop();
  return {
    jpg: "image/jpeg",
    jpeg: "image/jpeg",
    png: "image/png",
    webp: "image/webp",
  }[extension];
}

async function runBounded(tasks, concurrency = 6) {
  let next = 0;
  let failure = null;
  async function worker() {
    while (!failure && next < tasks.length) {
      const index = next;
      next += 1;
      try {
        await tasks[index]();
      } catch (error) {
        failure ||= error;
      }
    }
  }
  await Promise.all(
    Array.from({ length: Math.min(concurrency, tasks.length) }, worker),
  );
  if (failure) throw failure;
}

async function uploadTarget(target, file) {
  if (!target.multipart) {
    await directUpload(target.upload_url, file, target.headers);
    return;
  }
  const completed = [];
  await runBounded(
    target.parts.map((part) => async () => {
      const start = (part.part_number - 1) * target.part_size;
      const bytes = file.slice(
        start,
        Math.min(file.size, start + target.part_size),
      );
      const etag = await directUploadPart(part.upload_url, bytes);
      completed.push({ part_number: part.part_number, etag });
    }),
  );
  await api(target.complete_url, {
    method: "POST",
    body: JSON.stringify({
      upload_id: target.multipart_upload_id,
      parts: completed,
    }),
  });
}
const initialState = {
  organizations: [],
  organizationUsers: [],
  events: [],
  participants: [],
  matches: [],
  deliveries: [],
  logs: [],
  services: [],
  uploads: [],
  jobs: [],
  team: [],
  emails: [],
  dashboard: null,
  organization: null,
  system: null,
};

export function PlatformProvider({ children }) {
  const { user, isAuthenticated } = useAuth();
  const [data, setData] = useState(initialState);
  const { pathname } = useLocation();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState(null);
  const [loadedScope, setLoadedScope] = useState(null);
  const requestVersion = useRef(0);
  const activeRequest = useRef(null);
  const workspaceKey = `${user?.id}:${user?.organizationId}:${user?.role}`;
  const scopeKey = `${workspaceKey}:${pathname}`;
  const currentScope = useRef(scopeKey);
  currentScope.current = scopeKey;

  const refresh = useCallback(
    async ({ background = false } = {}) => {
      if (!isAuthenticated) return;
      if (activeRequest.current?.scope === scopeKey)
        return activeRequest.current.promise;
      const version = ++requestVersion.current;
      if (!background) {
        setLoading(true);
        setError("");
      }
      const request = (async () => {
        try {
          const resources = [];
          const add = (path, map) => resources.push(api(path).then(map));
          if (user.role === "super_admin") {
            if (pathname === "/admin")
              add("/admin/dashboard", (dashboard) => ({ dashboard }));
            if (["/admin/organizations", "/admin/users"].includes(pathname))
              add("/admin/organizations", (result) => ({
                organizations: result.items,
              }));
            if (pathname === "/admin/users")
              add("/admin/users", (result) => ({
                organizationUsers: result.items,
              }));
            if (pathname === "/admin/logs")
              add("/admin/logs", (result) => ({
                logs: result.items,
                logTotal: result.total,
              }));
            if (["/admin", "/admin/system"].includes(pathname))
              add("/admin/system", (system) => ({
                system,
                services: system.services,
              }));
          } else if (user.role === "collaborator") {
            add("/collaborator/organizations", (result) => ({
              organizations: result.items,
            }));
            if (pathname === "/collaborator/events")
              add("/collaborator/events", (result) => ({
                events: result.items,
              }));
          } else if (pathname.startsWith("/organization")) {
            if (pathname === "/organization")
              add("/organization/dashboard", (dashboard) => ({ dashboard }));
            if (
              [
                "/organization/events",
                "/organization/uploads",
                "/organization/participants",
                "/organization/deliveries",
                "/organization/processing",
              ].includes(pathname)
            )
              add("/organization/events", (result) => ({
                events: result.items,
              }));
            if (pathname === "/organization/participants")
              add("/organization/participants", (result) => ({
                participants: result.items,
              }));
            if (pathname === "/organization/uploads")
              add("/organization/uploads", (result) => ({
                uploads: result.items,
                uploadTotal: result.total,
              }));
            if (pathname === "/organization/processing") {
              add("/organization/processing", (result) => ({
                jobs: result.items,
                jobTotal: result.total,
                processingStats: result.stats,
              }));
              add("/organization/matches", (result) => ({
                matches: result.items,
                matchTotal: result.total,
                matchStats: result.stats,
              }));
            }
            if (pathname === "/organization/deliveries") {
              add("/organization/deliveries", (result) => ({
                deliveries: result.items,
                deliveryStats: result.stats,
              }));
              if (user.role === "org_admin")
                add("/organization/emails", (result) => ({
                  emails: result.items,
                  emailTotal: result.total,
                }));
            }
            if (pathname === "/organization/logs")
              add("/organization/logs", (result) => ({
                logs: result.items,
                logTotal: result.total,
              }));
            if (pathname === "/organization/settings")
              add("/organization/settings", (organization) => ({
                organization,
              }));
            if (pathname === "/organization/team" && user.role === "org_admin")
              add("/organization/team", (result) => ({ team: result.items }));
          }
          const results = await Promise.all(resources);
          if (
            version !== requestVersion.current ||
            currentScope.current !== scopeKey
          )
            return;
          setData((current) => Object.assign({}, current, ...results));
          setLastUpdated(new Date());
          setLoadedScope(scopeKey);
          setError("");
        } catch (requestError) {
          if (
            version === requestVersion.current &&
            currentScope.current === scopeKey
          )
            setError(requestError.message);
        } finally {
          if (
            version === requestVersion.current &&
            currentScope.current === scopeKey
          )
            setLoading(false);
          if (activeRequest.current?.scope === scopeKey)
            activeRequest.current = null;
        }
      })();
      activeRequest.current = { scope: scopeKey, promise: request };
      return request;
    },
    [isAuthenticated, user?.role, pathname, scopeKey],
  );

  useEffect(() => {
    ++requestVersion.current;
    activeRequest.current = null;
    setData(initialState);
    setLastUpdated(null);
    setLoadedScope(null);
    setError("");
  }, [workspaceKey]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  useEffect(() => {
    if (!isAuthenticated) return undefined;
    const poll = () => {
      if (document.visibilityState === "visible") refresh({ background: true });
    };
    // Only load resources used by this screen and never overlap polling requests.
    const interval = window.setInterval(
      poll,
      pathname === "/organization/processing" ? 5000 : 20000,
    );
    document.addEventListener("visibilitychange", poll);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", poll);
    };
  }, [isAuthenticated, pathname, refresh]);

  const mutate = useCallback(
    async (path, options) => {
      const result = await api(path, options);
      await activeRequest.current?.promise;
      await refresh({ background: true });
      return result;
    },
    [refresh],
  );
  const value = useMemo(
    () => ({
      ...data,
      loading,
      error,
      lastUpdated,
      hasLoaded: loadedScope === scopeKey,
      refresh,
      addOrganization: (input) =>
        mutate(
          user?.role === "collaborator"
            ? "/collaborator/organizations"
            : "/admin/organizations",
          {
            method: "POST",
            body: JSON.stringify(input),
          },
        ),
      addCollaboratorEvent: (input) =>
        mutate("/collaborator/events", {
          method: "POST",
          body: JSON.stringify(input),
        }),
      updateOrganization: (id, input) =>
        mutate(`/admin/organizations/${id}`, {
          method: "PATCH",
          body: JSON.stringify(input),
        }),
      addOrganizationUser: (input) =>
        mutate("/admin/users", { method: "POST", body: JSON.stringify(input) }),
      addEvent: (input) =>
        mutate("/organization/events", {
          method: "POST",
          body: JSON.stringify(input),
        }),
      updateEventDelivery: (id, autoSend) =>
        mutate(`/v2/events/${id}/delivery-settings`, {
          method: "PATCH",
          body: JSON.stringify({ auto_send_gallery: autoSend }),
        }),
      approveEventDelivery: (id) =>
        mutate(`/v2/events/${id}/deliveries/send`, {
          method: "POST",
          headers: { "Idempotency-Key": uuid() },
        }),
      deleteEvent: (id) =>
        mutate(`/organization/events/${id}`, { method: "DELETE" }),
      inviteStaff: (input) =>
        mutate("/organization/team", {
          method: "POST",
          body: JSON.stringify(input),
        }),
      retryEmail: (id) =>
        mutate(`/organization/emails/${id}/retry`, { method: "POST" }),
      adminRetryEmail: (id) =>
        mutate(`/admin/emails/${id}/retry`, { method: "POST" }),
      validateParticipantImport: async (eventId, file) => {
        const body = new FormData();
        body.append("file", file);
        const response = await api(
          `/v2/events/${eventId}/participant-imports`,
          {
            method: "POST",
            body,
          },
        );
        return response.data;
      },
      confirmParticipantImport: async (eventId, importId) => {
        const response = await api(
          `/v2/events/${eventId}/participant-imports/${importId}/confirm`,
          {
            method: "POST",
            headers: { "Idempotency-Key": uuid() },
          },
        );
        await refresh({ background: true });
        return response.data;
      },
      uploadPhotos: async (eventId, files, onProgress = () => {}) => {
        const imageFiles = files.filter(
          (file) => !file.name.toLowerCase().endsWith(".zip"),
        );
        const archives = files.filter((file) =>
          file.name.toLowerCase().endsWith(".zip"),
        );
        let optimized = {
          files: imageFiles,
          originalBytes: imageFiles.reduce((sum, file) => sum + file.size, 0),
          outputBytes: imageFiles.reduce((sum, file) => sum + file.size, 0),
          optimizedCount: 0,
        };
        if (imageFiles.length) {
          onProgress({
            phase: "optimizing",
            completed: 0,
            total: imageFiles.length,
            percent: 0,
            message: `Right-sizing ${imageFiles.length} ${imageFiles.length === 1 ? "photo" : "photos"} for face detection…`,
          });
          optimized = await optimizeImagesForFaceDetection(imageFiles, {
            ...EVENT_PHOTO_OPTIONS,
            onItem: ({ completed, total }) =>
              onProgress({
                phase: "optimizing",
                completed,
                total,
                percent: Math.round((completed / total) * 15),
                message: `Right-sizing photos (${completed}/${total})…`,
              }),
          });
        }
        const uploadFiles = [...optimized.files, ...archives];
        const optimization = {
          optimizedCount: optimized.optimizedCount,
          bytesSaved: Math.max(
            0,
            optimized.originalBytes - optimized.outputBytes,
          ),
        };

        if (archives.length) {
          onProgress({
            phase: "uploading",
            completed: 0,
            total: uploadFiles.length,
            percent: 10,
            message: "Uploading archive…",
          });
          const body = new FormData();
          body.append("event_id", eventId);
          uploadFiles.forEach((file) => body.append("files", file));
          const result = await mutate("/organization/photos", {
            method: "POST",
            body,
          });
          onProgress({
            phase: "complete",
            completed: uploadFiles.length,
            total: uploadFiles.length,
            percent: 100,
            message: "Upload complete",
          });
          return { ...result, optimization };
        }
        let prepared = 0;
        onProgress({
          phase: "preparing",
          completed: 0,
          total: uploadFiles.length,
          percent: 0,
          message: `Preparing ${uploadFiles.length} ${uploadFiles.length === 1 ? "photo" : "photos"}…`,
        });
        const manifest = new Array(uploadFiles.length);
        await runBounded(
          uploadFiles.map((file, index) => async () => {
            const contentType = imageContentType(file);
            if (!contentType) {
              throw new Error(`${file.name} is not a supported image file`);
            }
            manifest[index] = {
              filename: file.webkitRelativePath || file.name,
              content_type: contentType,
              size_bytes: file.size,
              sha256: await checksum(file),
            };
            prepared += 1;
            onProgress({
              phase: "preparing",
              completed: prepared,
              total: uploadFiles.length,
              percent: 15 + Math.round((prepared / uploadFiles.length) * 10),
              message: `Preparing photos (${prepared}/${uploadFiles.length})…`,
            });
          }),
          4,
        );
        onProgress({
          phase: "reserving",
          completed: 0,
          total: uploadFiles.length,
          percent: 22,
          message: "Reserving storage…",
        });
        const reservation = await api(`/v2/events/${eventId}/upload-batches`, {
          method: "POST",
          body: JSON.stringify({
            expected_files: uploadFiles.length,
            reserved_bytes: uploadFiles.reduce(
              (sum, file) => sum + file.size,
              0,
            ),
          }),
        });
        const batchId = reservation.data.id;
        try {
          let uploaded = 0;
          for (let offset = 0; offset < uploadFiles.length; offset += 500) {
            const chunkFiles = uploadFiles.slice(offset, offset + 500);
            const presigned = await api(
              `/v2/events/${eventId}/upload-batches/${batchId}/presign`,
              {
                method: "POST",
                body: JSON.stringify({
                  files: manifest.slice(offset, offset + 500),
                }),
              },
            );
            onProgress({
              phase: "uploading",
              completed: uploaded,
              total: uploadFiles.length,
              percent: 25 + Math.round((uploaded / uploadFiles.length) * 65),
              message: `Uploading photos (${uploaded}/${uploadFiles.length})…`,
            });
            await runBounded(
              presigned.data.files.map((target, index) => async () => {
                await uploadTarget(target, chunkFiles[index]);
                uploaded += 1;
                onProgress({
                  phase: "uploading",
                  completed: uploaded,
                  total: uploadFiles.length,
                  percent:
                    25 + Math.round((uploaded / uploadFiles.length) * 65),
                  message: `Uploading photos (${uploaded}/${uploadFiles.length})…`,
                });
              }),
            );
          }
          onProgress({
            phase: "finalizing",
            completed: uploadFiles.length,
            total: uploadFiles.length,
            percent: 94,
            message: "Verifying uploads and creating processing jobs…",
          });
          const completed = await api(
            `/v2/events/${eventId}/upload-batches/${batchId}/complete`,
            {
              method: "POST",
              headers: { "Idempotency-Key": uuid() },
            },
          );
          await refresh({ background: true });
          onProgress({
            phase: "complete",
            completed: uploadFiles.length,
            total: uploadFiles.length,
            percent: 100,
            message: "Upload complete",
          });
          return {
            uploaded: completed.data.jobs,
            jobsPublished: completed.data.jobs.length,
            skipped: [],
            optimization,
          };
        } catch (uploadError) {
          // Release the reservation and remove partial objects when a batch
          // fails. The original error is the useful message for the user.
          try {
            await api(
              `/v2/events/${eventId}/upload-batches/${batchId}/cancel`,
              { method: "POST" },
            );
          } catch {
            // Server-side expiry remains a fallback if cleanup is unavailable.
          }
          throw uploadError;
        }
      },
      sendDelivery: (participantId) =>
        mutate(`/organization/deliveries/${participantId}/send`, {
          method: "POST",
        }),
      updateSettings: (input) =>
        mutate("/organization/settings", {
          method: "PATCH",
          body: JSON.stringify(input),
        }),
    }),
    [
      data,
      error,
      lastUpdated,
      loadedScope,
      scopeKey,
      loading,
      mutate,
      refresh,
      user?.role,
    ],
  );
  return (
    <PlatformContext.Provider value={value}>
      {children}
    </PlatformContext.Provider>
  );
}

export function usePlatform() {
  const context = useContext(PlatformContext);
  if (!context)
    throw new Error("usePlatform must be used inside PlatformProvider");
  return context;
}
