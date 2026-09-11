import { formatDateTime } from "../../lib/formatDate";
import PaginatedRegion from "../../components/PaginatedRegion";
import useAsyncAction from "../../hooks/useAsyncAction";
import Badge from "../../components/Badge";
import Icon from "../../components/Icon";
import { usePlatform } from "../../context/PlatformContext";
import usePagination from "../../hooks/usePagination";

export default function EmailOutbox({ embedded = false }) {
  const action = useAsyncAction();
  const { emails, emailTotal, retryEmail } = usePlatform();
  const emailsTable = usePagination(emails, "Email delivery records");
  return (
    <section
      id={embedded ? "email-delivery" : undefined}
      className={embedded ? "email-outbox-section" : "page"}
    >
      <div className={embedded ? "section-head" : "page-head"}>
        <div>
          <p className="eyebrow">Notification service</p>
          {embedded ? <h3>Email delivery</h3> : <h1>Email delivery</h1>}
          <p>
            Invitations, enrollment links, and private galleries · Showing{" "}
            {emails.length} of {emailTotal ?? emails.length} email records.
          </p>
        </div>
      </div>
      {action.error ? (
        <p className="notice error" role="alert">
          {action.error}
        </p>
      ) : null}
      <PaginatedRegion className="card table-wrap" pagination={emailsTable}>
        <table>
          <thead>
            <tr>
              <th>Recipient</th>
              <th>Subject</th>
              <th>Provider</th>
              <th>Status</th>
              <th className="numeric">Attempts</th>
              <th>Sent / next attempt</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {emailsTable.rows.map((email) => (
              <tr key={email.id}>
                <td>{email.recipient}</td>
                <td>
                  <strong>{email.subject}</strong>
                  {email.error ? (
                    <span className="table-error">{email.error}</span>
                  ) : null}
                </td>
                <td>{email.provider}</td>
                <td>
                  <Badge status={email.status} />
                </td>
                <td className="numeric">{email.attempts}</td>
                <td>
                  {email.sentAt
                    ? formatDateTime(email.sentAt)
                    : email.nextAttemptAt
                      ? formatDateTime(email.nextAttemptAt)
                      : "—"}
                </td>
                <td>
                  {email.status === "failed" ? (
                    <button
                      className="btn small"
                      disabled={action.pending}
                      onClick={() => action.run(() => retryEmail(email.id))}
                    >
                      <Icon name="processing" size={14} /> Retry
                    </button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!emails.length ? (
          <p className="empty-note">No email has been queued.</p>
        ) : null}
      </PaginatedRegion>
    </section>
  );
}
