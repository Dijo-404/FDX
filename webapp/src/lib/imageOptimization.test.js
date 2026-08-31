import assert from "node:assert/strict";
import test from "node:test";
import {
  containedDimensions,
  hasExifMetadata,
  jpegFilename,
} from "./imageOptimization.js";

test("containedDimensions downsizes the longest edge without changing aspect ratio", () => {
  assert.deepEqual(containedDimensions(6000, 4000, 1920), {
    width: 1920,
    height: 1280,
  });
  assert.deepEqual(containedDimensions(1200, 1600, 1920), {
    width: 1200,
    height: 1600,
  });
});

test("jpegFilename preserves a selected folder path", () => {
  assert.equal(jpegFilename("ceremony/IMG_0001.PNG"), "ceremony/IMG_0001.jpg");
  assert.equal(jpegFilename("portrait"), "portrait.jpg");
});

test("hasExifMetadata detects an EXIF marker without reading image pixels", async () => {
  const withExif = new Blob([
    new Uint8Array([0xff, 0xd8, 0xff, 0xe1, 0x45, 0x78, 0x69, 0x66, 0, 0]),
  ]);
  const withoutExif = new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xdb])]);
  assert.equal(await hasExifMetadata(withExif), true);
  assert.equal(await hasExifMetadata(withoutExif), false);
});
