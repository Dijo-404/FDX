export function paginationState(total, requestedPage, requestedSize = 20) {
  const pageSize = [10, 20, 50].includes(Number(requestedSize))
    ? Number(requestedSize)
    : 20;
  const pageCount = Math.max(1, Math.ceil(total / pageSize));
  const parsed = Number(requestedPage);
  const page = Math.min(
    pageCount,
    Math.max(1, Number.isSafeInteger(parsed) ? parsed : 1),
  );
  return {
    page,
    pageSize,
    pageCount,
    start: total ? (page - 1) * pageSize + 1 : 0,
    end: Math.min(total, page * pageSize),
    total,
  };
}
