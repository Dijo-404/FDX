import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../lib/api";
import { paginationState } from "../lib/pagination";

export default function useRemotePagination(endpoint, label, refreshKey) {
  const [params, setParams] = useSearchParams();
  const key = label.toLowerCase().replace(/[^a-z0-9]+/g, "-");
  const rawPage = Number(params.get(`${key}-page`));
  const page = Number.isSafeInteger(rawPage) && rawPage > 0 ? rawPage : 1;
  const { pageSize } = paginationState(0, 1, params.get(`${key}-size`));
  const requestKey = `${endpoint}?page=${page}&page_size=${pageSize}`;
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    api(requestKey, { signal: controller.signal })
      .then((response) => {
        if (!controller.signal.aborted) {
          const lastPage = Math.max(
            1,
            Math.ceil(response.meta.total / pageSize),
          );
          if (page > lastPage) {
            setParams(
              () => {
                const next = new URLSearchParams(window.location.search);
                next.set(`${key}-page`, String(lastPage));
                return next;
              },
              { replace: true },
            );
          } else
            setResult({
              key: requestKey,
              rows: response.data,
              total: response.meta.total,
            });
        }
      })
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [requestKey, refreshKey, attempt, page, pageSize, key, setParams]);
  const total = result?.total ?? 0;
  const state = paginationState(total, page, pageSize);
  return {
    ...state,
    label,
    page,
    rows: result?.key === requestKey ? result.rows : [],
    loading: loading || (!error && result?.key !== requestKey),
    error,
    retry: () => setAttempt((value) => value + 1),
    change(nextPage, size = pageSize) {
      setParams(() => {
        const next = new URLSearchParams(window.location.search);
        if (nextPage === 1) next.delete(`${key}-page`);
        else next.set(`${key}-page`, String(nextPage));
        next.set(`${key}-size`, String(size));
        return next;
      });
    },
  };
}
