import { useSearchParams } from "react-router-dom";
import { paginationState } from "../lib/pagination";

export default function usePagination(records, label) {
  const [params, setParams] = useSearchParams();
  const key = label.toLowerCase().replace(/[^a-z0-9]+/g, "-");
  const sortFields = ["name", "timestamp", "createdAt", "date"].filter(
    (field) => records.some((record) => typeof record[field] === "string"),
  );
  const sort = params.get(`${key}-sort`) || "default";
  const [field, direction] = sort.split(":");
  const sorted = sortFields.includes(field)
    ? [...records].sort(
        (a, b) =>
          String(a[field] ?? "").localeCompare(
            String(b[field] ?? ""),
            undefined,
            { numeric: true },
          ) * (direction === "desc" ? -1 : 1),
      )
    : records;
  const state = paginationState(
    records.length,
    params.get(`${key}-page`),
    params.get(`${key}-size`),
  );
  function change(page, pageSize = state.pageSize) {
    setParams(() => {
      const next = new URLSearchParams(window.location.search);
      if (page === 1) next.delete(`${key}-page`);
      else next.set(`${key}-page`, String(page));
      next.set(`${key}-size`, String(pageSize));
      return next;
    });
  }
  return {
    ...state,
    label,
    rows: sorted.slice(state.start ? state.start - 1 : 0, state.end),
    sort,
    sortFields,
    changeSort(value) {
      setParams(() => {
        const next = new URLSearchParams(window.location.search);
        next.delete(`${key}-page`);
        if (value === "default") next.delete(`${key}-sort`);
        else next.set(`${key}-sort`, value);
        return next;
      });
    },
    change,
  };
}
