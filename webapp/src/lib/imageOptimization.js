const JPEG_TYPE = "image/jpeg";

export const EVENT_PHOTO_OPTIONS = Object.freeze({
  maxDimension: 1920,
  minDimension: 1280,
  targetBytes: 2 * 1024 * 1024,
  quality: 0.88,
  minQuality: 0.78,
});

export const SELFIE_OPTIONS = Object.freeze({
  maxDimension: 1280,
  minDimension: 960,
  targetBytes: 1024 * 1024,
  quality: 0.9,
  minQuality: 0.8,
});

export function containedDimensions(width, height, maxDimension) {
  if (width <= 0 || height <= 0 || maxDimension <= 0) {
    throw new Error("Image dimensions must be positive");
  }
  const scale = Math.min(1, maxDimension / Math.max(width, height));
  return {
    width: Math.max(1, Math.round(width * scale)),
    height: Math.max(1, Math.round(height * scale)),
  };
}

export function jpegFilename(filename) {
  const path = filename.split("/");
  const basename = path.pop() || "photo";
  const stem = basename.replace(/\.[^.]+$/, "") || "photo";
  return [...path, `${stem}.jpg`].join("/");
}

export async function hasExifMetadata(file) {
  // EXIF is stored near the start of JPEG/WebP files. Restricting the read
  // avoids copying a multi-megabyte photo merely to decide whether to keep it.
  const bytes = new Uint8Array(
    await file.slice(0, Math.min(file.size, 256 * 1024)).arrayBuffer(),
  );
  const marker = [0x45, 0x78, 0x69, 0x66]; // "Exif"
  for (let index = 0; index <= bytes.length - marker.length; index += 1) {
    if (marker.every((byte, offset) => bytes[index + offset] === byte)) {
      return true;
    }
  }
  return false;
}

function qualitySteps(initialQuality, minQuality) {
  return [...new Set([initialQuality, 0.84, 0.8, minQuality])]
    .filter((quality) => quality <= initialQuality && quality >= minQuality)
    .sort((left, right) => right - left);
}

async function decodeImage(file) {
  if (typeof createImageBitmap === "function") {
    let bitmap;
    try {
      // Applying EXIF orientation before drawing prevents sideways uploads.
      bitmap = await createImageBitmap(file, {
        imageOrientation: "from-image",
      });
    } catch {
      bitmap = await createImageBitmap(file);
    }
    return {
      source: bitmap,
      width: bitmap.width,
      height: bitmap.height,
      close: () => bitmap.close(),
    };
  }

  if (typeof document === "undefined") {
    throw new Error("This browser cannot decode images for optimization");
  }
  const url = URL.createObjectURL(file);
  try {
    const image = new Image();
    image.decoding = "async";
    image.src = url;
    await image.decode();
    return {
      source: image,
      width: image.naturalWidth,
      height: image.naturalHeight,
      close: () => {},
    };
  } finally {
    URL.revokeObjectURL(url);
  }
}

function createCanvas(width, height) {
  if (typeof OffscreenCanvas === "function") {
    return new OffscreenCanvas(width, height);
  }
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  return canvas;
}

async function canvasBlob(canvas, quality) {
  if (typeof canvas.convertToBlob === "function") {
    return canvas.convertToBlob({ type: JPEG_TYPE, quality });
  }
  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) =>
        blob
          ? resolve(blob)
          : reject(new Error("The image could not be encoded")),
      JPEG_TYPE,
      quality,
    );
  });
}

function asJpegFile(blob, source) {
  const sourcePath = source.webkitRelativePath || source.name;
  const relativePath = jpegFilename(sourcePath);
  const name = relativePath.split("/").pop();
  const file = new File([blob], name, {
    type: JPEG_TYPE,
    lastModified: source.lastModified,
  });
  if (source.webkitRelativePath) {
    Object.defineProperty(file, "webkitRelativePath", {
      value: relativePath,
      configurable: true,
    });
  }
  return file;
}

function preserveRelativePath(result, source) {
  if (source.webkitRelativePath && !result.file.webkitRelativePath) {
    Object.defineProperty(result.file, "webkitRelativePath", {
      value: result.changed
        ? jpegFilename(source.webkitRelativePath)
        : source.webkitRelativePath,
      configurable: true,
    });
  }
  return result;
}

/**
 * Resize-first image preparation for face detection. Re-encoding through a
 * canvas also removes EXIF metadata while retaining RGB color.
 */
export async function optimizeImageForFaceDetection(file, options = {}) {
  const settings = { ...EVENT_PHOTO_OPTIONS, ...options };
  const decoded = await decodeImage(file).catch((error) => {
    throw new Error(
      `${file.name}: ${error.message || "image decoding failed"}`,
    );
  });

  try {
    const sourceLongestEdge = Math.max(decoded.width, decoded.height);
    const alreadyRightSized = sourceLongestEdge <= settings.maxDimension;
    // Avoid generation loss when a JPEG/WebP is already within both budgets.
    if (
      alreadyRightSized &&
      file.size <= settings.targetBytes &&
      ["image/jpeg", "image/webp"].includes(file.type) &&
      !(await hasExifMetadata(file))
    ) {
      return {
        file,
        changed: false,
        width: decoded.width,
        height: decoded.height,
      };
    }

    const dimensionFloor = Math.min(sourceLongestEdge, settings.minDimension);
    let dimensionLimit = Math.min(sourceLongestEdge, settings.maxDimension);
    let smallest = null;

    while (true) {
      const dimensions = containedDimensions(
        decoded.width,
        decoded.height,
        dimensionLimit,
      );
      const canvas = createCanvas(dimensions.width, dimensions.height);
      const context = canvas.getContext("2d", { alpha: false });
      if (!context)
        throw new Error("This browser cannot create an image canvas");
      context.fillStyle = "#fff";
      context.fillRect(0, 0, dimensions.width, dimensions.height);
      context.imageSmoothingEnabled = true;
      context.imageSmoothingQuality = "high";
      context.drawImage(
        decoded.source,
        0,
        0,
        dimensions.width,
        dimensions.height,
      );

      let candidateAtThisSize = null;
      for (const quality of qualitySteps(
        settings.quality,
        settings.minQuality,
      )) {
        const blob = await canvasBlob(canvas, quality);
        const candidate = { blob, quality, ...dimensions };
        if (!smallest || blob.size < smallest.blob.size) smallest = candidate;
        candidateAtThisSize = candidate;
        if (blob.size <= settings.targetBytes) {
          return {
            file: asJpegFile(blob, file),
            changed: true,
            width: dimensions.width,
            height: dimensions.height,
            quality,
          };
        }
      }

      if (dimensionLimit <= dimensionFloor) break;
      // File size is roughly proportional to pixel count. Estimate the next
      // useful edge length, but keep reductions gradual to protect small faces.
      const estimatedScale = Math.sqrt(
        settings.targetBytes / candidateAtThisSize.blob.size,
      );
      const nextLimit = Math.floor(
        dimensionLimit * Math.min(0.9, Math.max(0.75, estimatedScale * 0.96)),
      );
      dimensionLimit = Math.max(dimensionFloor, nextLimit);
    }

    return {
      file: asJpegFile(smallest.blob, file),
      changed: true,
      width: smallest.width,
      height: smallest.height,
      quality: smallest.quality,
      targetExceeded: smallest.blob.size > settings.targetBytes,
    };
  } finally {
    decoded.close();
  }
}

function createBackgroundWorker() {
  if (
    typeof Worker !== "function" ||
    typeof OffscreenCanvas !== "function" ||
    typeof createImageBitmap !== "function"
  ) {
    return null;
  }
  try {
    return new Worker(
      new URL("./imageOptimization.worker.js", import.meta.url),
      {
        type: "module",
      },
    );
  } catch {
    return null;
  }
}

function optimizeInWorker(worker, file, options) {
  return new Promise((resolve, reject) => {
    const handleMessage = (event) => {
      cleanup();
      if (event.data.error) reject(new Error(event.data.error));
      else resolve(preserveRelativePath(event.data.result, file));
    };
    const handleError = (event) => {
      cleanup();
      reject(new Error(event.message || "Image optimization worker failed"));
    };
    const cleanup = () => {
      worker.removeEventListener("message", handleMessage);
      worker.removeEventListener("error", handleError);
    };
    worker.addEventListener("message", handleMessage);
    worker.addEventListener("error", handleError);
    worker.postMessage({ file, options });
  });
}

export async function optimizeImageOffMainThread(file, options = {}) {
  const backgroundWorker = createBackgroundWorker();
  if (!backgroundWorker) return optimizeImageForFaceDetection(file, options);
  try {
    return await optimizeInWorker(backgroundWorker, file, options);
  } finally {
    backgroundWorker.terminate();
  }
}

export async function optimizeImagesForFaceDetection(
  files,
  { onItem = () => {}, concurrency = 2, ...options } = {},
) {
  const output = new Array(files.length);
  let cursor = 0;
  let completed = 0;

  async function processQueue() {
    const backgroundWorker = createBackgroundWorker();
    try {
      while (cursor < files.length) {
        const index = cursor++;
        const source = files[index];
        const result = backgroundWorker
          ? await optimizeInWorker(backgroundWorker, source, options)
          : await optimizeImageForFaceDetection(source, options);
        output[index] = result;
        completed += 1;
        onItem({ completed, total: files.length, source, ...result });
      }
    } finally {
      backgroundWorker?.terminate();
    }
  }

  await Promise.all(
    Array.from({ length: Math.min(concurrency, files.length) }, () =>
      processQueue(),
    ),
  );
  return {
    files: output.map((result) => result.file),
    originalBytes: files.reduce((sum, file) => sum + file.size, 0),
    outputBytes: output.reduce((sum, result) => sum + result.file.size, 0),
    optimizedCount: output.filter((result) => result.changed).length,
  };
}
