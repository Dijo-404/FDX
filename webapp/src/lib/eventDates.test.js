import assert from "node:assert/strict";
import test from "node:test";
import { localDate, retentionExpiry } from "./eventDates.js";

test("event dates use the calendar day selected in the browser", () => {
  assert.equal(localDate(new Date(2026, 0, 1, 0, 1)), "2026-01-01");
});

test("retention expiry follows calendar changes and handles a cleared date", () => {
  assert.equal(retentionExpiry("2028-02-28", 2), "2028-03-01");
  assert.equal(retentionExpiry("2026-12-31", 1), "2027-01-01");
  assert.equal(retentionExpiry("", 90), "");
});
