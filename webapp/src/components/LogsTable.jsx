import useInfiniteScroll from "../hooks/useInfiniteScroll";

const LEVEL_TONE = { info: "success", warning: "warning", danger: "danger" };

export default function LogsTable({ logs, total, title, subtitle }) {
  const logsTable = useInfiniteScroll(logs, `${title} records`);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h2>{title}</h2>
          <p>{subtitle}</p>
          <p>
            Showing the latest {logs.length.toLocaleString()} of{" "}
            {(total ?? logs.length).toLocaleString()} audit records
          </p>
        </div>
      </div>

      <div
        className="card table-wrap infinite-scroll"
        {...logsTable.scrollProps}
      >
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
                <td>{log.timestamp}</td>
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
        {!logs.length ? (
          <p className="empty-note">No audit activity recorded yet.</p>
        ) : null}
      </div>
    </div>
  );
}
