import { useId } from "react";
import PageState from "./PageState";

export default function PaginatedRegion({
  pagination,
  className = "table-wrap",
  children,
}) {
  const id = useId();
  const { label, page, pageCount, pageSize, start, end, total, change } =
    pagination;
  return (
    <section className="paginated-region" aria-label={label}>
      <div
        id={id}
        className={className}
        role="region"
        aria-label={`${label} results`}
        tabIndex={0}
      >
        <PageState
          loading={pagination.loading}
          error={pagination.error}
          onRetry={pagination.retry}
        >
          {children}
        </PageState>
        {!total && !pagination.loading && !pagination.error && (
          <p className="pagination-empty">
            No matching records. Try clearing your filters, or return after
            records have been added.
          </p>
        )}
      </div>
      <div className="pagination">
        {pagination.sortFields?.length > 0 && (
          <label className="pagination-size">
            Sort by
            <select
              value={pagination.sort}
              onChange={(event) => pagination.changeSort(event.target.value)}
            >
              <option value="default">Default order</option>
              {pagination.sortFields.flatMap((field) =>
                ["asc", "desc"].map((direction) => (
                  <option
                    key={`${field}:${direction}`}
                    value={`${field}:${direction}`}
                  >
                    {field === "name"
                      ? `Name ${direction === "asc" ? "A–Z" : "Z–A"}`
                      : `Date ${direction === "asc" ? "oldest first" : "newest first"}`}
                  </option>
                )),
              )}
            </select>
          </label>
        )}
        <p role="status" aria-live="polite">
          Showing {start.toLocaleString()}–{end.toLocaleString()} of{" "}
          {total.toLocaleString()}
        </p>
        <label className="pagination-size">
          Rows per page
          <select
            value={pageSize}
            onChange={(event) => change(1, Number(event.target.value))}
          >
            {[10, 20, 50].map((size) => (
              <option key={size} value={size}>
                {size}
              </option>
            ))}
          </select>
        </label>
        <nav aria-label={`${label} pages`}>
          <button
            type="button"
            className="btn small"
            aria-controls={id}
            disabled={pagination.loading || page <= 1}
            onClick={() => change(page - 1)}
          >
            Previous
          </button>
          <span>
            Page {page.toLocaleString()} of {pageCount.toLocaleString()}
          </span>
          <button
            type="button"
            className="btn small"
            aria-controls={id}
            disabled={pagination.loading || page >= pageCount}
            onClick={() => change(page + 1)}
          >
            Next
          </button>
        </nav>
      </div>
    </section>
  );
}
