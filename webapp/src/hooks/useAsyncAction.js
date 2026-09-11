import { useRef, useState } from "react";

export default function useAsyncAction() {
  const active = useRef(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  async function run(action) {
    if (active.current) return;
    active.current = true;
    setPending(true);
    setError("");
    try {
      return await action();
    } catch (requestError) {
      setError(
        requestError.message ||
          "This action could not be completed. Please try again.",
      );
      return undefined;
    } finally {
      active.current = false;
      setPending(false);
    }
  }
  return { run, pending, error, clearError: () => setError("") };
}
