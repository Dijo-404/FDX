import { formatDateTime } from "../lib/formatDate";
import PaginatedRegion from "./PaginatedRegion";
import useRemotePagination from "../hooks/useRemotePagination";
import { usePlatform } from "../context/PlatformContext";

const LEVEL_TONE = { info: "success", warning: "warning", danger: "danger" };

export default function LogsTable({ endpoint, title, subtitle }) {
  const { lastUpdated } = usePlatform();
  const logsTable = useRemotePagination(
    endpoint,
    `${title} records`,
    lastUpdated,
  );

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>{title}</h1>
          <p>{subtitle}</p>
          <p>Most recent activity first</p>
        </div>
      </div>

      <PaginatedRegion className="card table-wrap" pagination={logsTable}>
        <table>
          <thead>
            <tr>
              <th>Timestamp</th>
              <th>Actor</th>
              <th>Action</th>
              <th>Details</th>
            </tr>
          </thead>
          <tbody>
            {logsTable.rows.map((log) => (
              <tr key={log.id}>
                <td>{formatDateTime(log.created_at)}</td>
                <td>{log.actor}</td>
                <td>
                  <span
                    className={`badge ${LEVEL_TONE[log.level] ?? "warning"}`}
                  >
                    <span className="dot" />
                    {log.action}
                  </span>
                </td>
                <td>{log.details}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!logsTable.rows.length ? (
          <p className="empty-note">No audit activity recorded yet.</p>
        ) : null}
      </PaginatedRegion>
    </div>
  );
}
