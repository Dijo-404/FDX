import PaginatedRegion from "../../components/PaginatedRegion";
import useAsyncAction from "../../hooks/useAsyncAction";
import Badge from "../../components/Badge";
import Icon from "../../components/Icon";
import PageState from "../../components/PageState";
import StatCard from "../../components/StatCard";
import { usePlatform } from "../../context/PlatformContext";
import usePagination from "../../hooks/usePagination";
export default function SystemHealth() {
  const action = useAsyncAction();
  const { system, loading, error, adminRetryEmail } = usePlatform();
  const queues = system?.queues ?? {};
  const services = system?.services ?? [];
  const emailsTable = usePagination(
    system?.recentEmails ?? [],
    "System email delivery records",
  );
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p className="eyebrow">Platform operations</p>
          <h1>System health</h1>
          <p>Live infrastructure checks and queue pressure.</p>
        </div>
      </div>
      {action.error ? (
        <p className="notice error" role="alert">
          {action.error}
        </p>
      ) : null}
      <PageState loading={loading && !system} error={!system ? error : ""}>
        {system ? (
          <>
            <div className="stat-grid">
              <StatCard
                icon="health"
                label="Services healthy"
                value={`${services.filter((x) => x.status === "healthy").length}/${services.length}`}
                hint={system.status}
              />
              <StatCard
                icon="processing"
                label="Jobs in queue"
                value={queues.queued ?? 0}
                hint={`${queues.failed ?? 0} failed`}
              />
              <StatCard
                icon="face"
                label="Processing"
                value={queues.processing ?? 0}
                hint="Kafka workers"
              />
              <StatCard
                icon="delivery"
                label="Emails sent"
                value={system.emails?.sent ?? 0}
                hint={`${system.emails?.failed ?? 0} failed`}
              />
            </div>
            <div className="two-col">
              <section className="card section">
                <div className="section-head">
                  <div>
                    <h3>Services</h3>
                    <p>Live checks from each dependency</p>
                  </div>
                </div>
                <div className="service-list">
                  {services.map((service) => (
                    <div className="service-line" key={service.name}>
                      <div>
                        <span className={`service-status ${service.status}`} />
                        <strong>{service.name}</strong>
                      </div>
                      <span>{service.detail}</span>
                      <Badge status={service.status} />
                    </div>
                  ))}
                </div>
              </section>
              <section className="card section">
                <div className="section-head">
                  <div>
                    <h3>Job queues</h3>
                    <p>PostgreSQL-backed job state</p>
                  </div>
                </div>
                {Object.entries(queues).length ? (
                  Object.entries(queues).map(([name, value]) => (
                    <div className="queue-row" key={name}>
                      <div>
                        <strong>{name}</strong>
                        <span>{value} jobs</span>
                      </div>
                      <div className="progress-track">
                        <span
                          style={{
                            width: `${Object.values(queues).reduce((sum, count) => sum + count, 0) ? (value / Object.values(queues).reduce((sum, count) => sum + count, 0)) * 100 : 0}%`,
                          }}
                        />
                      </div>
                    </div>
                  ))
                ) : (
                  <p className="empty-note">No jobs have been submitted.</p>
                )}
              </section>
            </div>
            <section className="card section">
              <div className="section-head">
                <div>
                  <h3>Email delivery</h3>
                  <p>Persistent provider results and retry state</p>
                </div>
              </div>
              <PaginatedRegion className="table-wrap" pagination={emailsTable}>
                <table>
                  <thead>
                    <tr>
                      <th>Recipient</th>
                      <th>Subject</th>
                      <th>Provider</th>
                      <th>Status</th>
                      <th className="numeric">Attempts</th>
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
                          {email.status === "failed" ? (
                            <button
                              className="btn small"
                              disabled={action.pending}
                              onClick={() =>
                                action.run(() => adminRetryEmail(email.id))
                              }
                            >
                              <Icon name="processing" size={14} /> Retry
                            </button>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!system.recentEmails?.length ? (
                  <p className="empty-note">No email has been queued.</p>
                ) : null}
              </PaginatedRegion>
            </section>
          </>
        ) : null}
      </PageState>
    </div>
  );
}
