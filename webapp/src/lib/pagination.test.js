import assert from "node:assert/strict";
import test from "node:test";
import { paginationState } from "./pagination.js";

test("pagination clamps invalid URL values and handles empty and shrinking collections", () => {
  assert.deepEqual(paginationState(0, -1, 1000), {
    page: 1,
    pageSize: 20,
    pageCount: 1,
    start: 0,
    end: 0,
    total: 0,
  });
  assert.equal(paginationState(45, "2", "20").start, 21);
  assert.equal(paginationState(45, "3", "20").end, 45);
  assert.equal(paginationState(9, "3", "20").page, 1);
  for (const invalid of ["NaN", "Infinity", "2.5", "-3"])
    assert.equal(paginationState(45, invalid).page, 1);
});
