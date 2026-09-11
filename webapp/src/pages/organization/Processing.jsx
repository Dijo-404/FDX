import { formatDateTime } from "../../lib/formatDate";
import PaginatedRegion from "../../components/PaginatedRegion";
import Badge from "../../components/Badge";
import StatCard from "../../components/StatCard";
import { usePlatform } from "../../context/PlatformContext";
import usePagination from "../../hooks/usePagination";
import FaceMatches from "./FaceMatches";
export default function Processing() {
  const { jobs, jobTotal, processingStats, matchStats } = usePlatform();
  const stats = processingStats ?? {};
  const jobsScroll = usePagination(jobs, "Processing job records");

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p className="eyebrow">ML pipeline</p>
          <h1>Processing & face matches</h1>
          <p>Monitor ingestion and automatic identity results in one place.</p>
        </div>
      </div>
      <div className="stat-grid">
        <StatCard
          icon="processing"
          label="Active jobs"
          value={stats.activeJobs ?? 0}
          hint="Queued or processing"
        />
        <StatCard
          icon="face"
          label="Unique faces"
          value={(
            stats.uniqueFaces ??
            stats.facesDetected ??
            0
          ).toLocaleString()}
          hint={`${(stats.faceDetections ?? 0).toLocaleString()} detections indexed`}
        />
        <StatCard
          icon="health"
          label="Completed"
          value={stats.completedJobs ?? 0}
          hint="Photos processed successfully"
        />
        <StatCard
          icon="close"
          label="Failed"
          value={stats.failedJobs ?? 0}
          hint="Requires attention"
        />
      </div>
      <section className="card section">
        <div className="section-head">
          <div>
            <h3>Processing jobs</h3>
            <p>
              Showing the latest {jobs.length.toLocaleString()} of{" "}
              {(jobTotal ?? jobs.length).toLocaleString()} processing jobs
            </p>
          </div>
        </div>
        <PaginatedRegion className="service-list" pagination={jobsScroll}>
          {jobsScroll.rows.map((job) => (
            <div className="job-row" key={job.id}>
              <div>
                <strong>
                  {job.type} · {job.photoId?.slice(0, 8)}
                </strong>
                <span>{job.error || formatDateTime(job.createdAt)}</span>
              </div>
              {job.worker && job.worker !== "queued" ? (
                <code>{job.worker}</code>
              ) : (
                <span />
              )}
              <Badge status={job.status} />
            </div>
          ))}
          {!jobs.length ? (
            <p className="empty-note">
              Upload event photos to create processing jobs.
            </p>
          ) : null}
        </PaginatedRegion>
      </section>
      <FaceMatches embedded />
      <section className="card section">
        <div className="section-head">
          <div>
            <h3>Confidence policy</h3>
            <p>Conservative matching protects participant privacy</p>
          </div>
        </div>
        <div className="confidence-list">
          <div className="high">
            <strong>High confidence</strong>
            <span>
              {matchStats?.confidenceThreshold != null
                ? `≥ ${Math.round(matchStats.confidenceThreshold * 100)}%`
                : "Server policy enforced"}
            </span>
            <p>Automatically assigned when runner-up margin is safe</p>
          </div>
          <div className="low">
            <strong>Below threshold</strong>
            <span>
              {matchStats?.confidenceThreshold != null
                ? `< ${Math.round(matchStats.confidenceThreshold * 100)}%`
                : "Below the required confidence"}
            </span>
            <p>Kept unknown; there is no manual approval override</p>
          </div>
        </div>
      </section>
    </div>
  );
}
