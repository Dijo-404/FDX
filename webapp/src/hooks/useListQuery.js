import { useSearchParams } from "react-router-dom";

// Change a filter and reset pagination in the same URL update. Never include
// credentials, enrollment links, or form values in these parameters.
export default function useListQuery(key, fallback = "") {
  const [params, setParams] = useSearchParams();
  return [
    params.get(key) ?? fallback,
    (value) =>
      setParams(
        () => {
          const next = new URLSearchParams(window.location.search);
          if (value === fallback) next.delete(key);
          else next.set(key, value);
          for (const name of [...next.keys()]) {
            if (name.endsWith("-page")) next.delete(name);
          }
          return next;
        },
        { replace: true },
      ),
  ];
}
