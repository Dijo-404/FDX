import assert from "node:assert/strict";
import test from "node:test";
import {
  absoluteExportUrl,
  exportProviderUrl,
  exportShareContent,
} from "./exportShare.js";

test("absoluteExportUrl preserves signed URLs and expands local exports", () => {
  assert.equal(
    absoluteExportUrl("/api/v2/gallery/export.zip", "https://photos.example"),
    "https://photos.example/api/v2/gallery/export.zip",
  );
  assert.equal(
    absoluteExportUrl(
      "https://storage.example/export.zip?signature=abc",
      "https://photos.example",
    ),
    "https://storage.example/export.zip?signature=abc",
  );
});

test("exportShareContent describes the selected photos and link expiry", () => {
  const content = exportShareContent({
    eventName: "Launch Day",
    photoCount: 3,
    url: "https://photos.example/export.zip",
  });

  assert.equal(content.subject, "Photos from Launch Day");
  assert.match(content.body, /your 3 selected photos/);
  assert.match(content.body, /https:\/\/photos\.example\/export\.zip/);
  assert.match(content.body, /expires soon/);

  const singlePhoto = exportShareContent({
    eventName: "Launch Day",
    photoCount: 1,
    url: "https://photos.example/photo.jpg",
  });
  assert.match(singlePhoto.body, /^Here is your photo/);
});

test("provider URLs safely encode export content", () => {
  const content = {
    subject: "Photos & memories",
    body: "Download: https://photos.example/file?a=1&b=2",
  };

  const whatsapp = new URL(exportProviderUrl("whatsapp", content));
  assert.equal(whatsapp.hostname, "wa.me");
  assert.equal(whatsapp.searchParams.get("text"), content.body);

  const email = new URL(exportProviderUrl("email", content));
  assert.equal(email.protocol, "mailto:");
  assert.equal(email.searchParams.get("subject"), content.subject);
  assert.equal(email.searchParams.get("body"), content.body);

  const outlook = new URL(exportProviderUrl("outlook", content));
  assert.equal(outlook.hostname, "outlook.office.com");
  assert.equal(outlook.searchParams.get("subject"), content.subject);
  assert.equal(outlook.searchParams.get("body"), `${content.body}\n`);
});
