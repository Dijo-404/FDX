import assert from "node:assert/strict";
import test from "node:test";
import { eventWorkflow } from "./eventWorkflow.js";

test("progress comes from completed photos, never a status estimate", () => {
  assert.equal(eventWorkflow({ status: "processing", photos: 100 }).percent, 0);
  const workflow = eventWorkflow({
    deliveryReadiness: {
      photosTotal: 200,
      photosReady: 57,
      state: "processing",
      ready: false,
    },
  });
  assert.equal(workflow.percent, 29);
  assert.equal(workflow.canApprove, false);
});

test("approval requires server readiness and an awaiting delivery state", () => {
  for (const state of [
    "uploading",
    "processing",
    "processing_failed",
    "no_matches",
    "delivering",
    "delivered",
  ]) {
    assert.equal(
      eventWorkflow({ deliveryReadiness: { ready: true, state } }).canApprove,
      false,
    );
  }
  assert.equal(
    eventWorkflow({
      deliveryReadiness: { ready: true, state: "awaiting_approval" },
    }).canApprove,
    true,
  );
  assert.equal(
    eventWorkflow({
      deliveryReadiness: { ready: false, state: "awaiting_approval" },
    }).canApprove,
    false,
  );
});
