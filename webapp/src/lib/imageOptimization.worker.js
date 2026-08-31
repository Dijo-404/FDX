import { optimizeImageForFaceDetection } from "./imageOptimization";

self.addEventListener("message", async (event) => {
  try {
    const result = await optimizeImageForFaceDetection(
      event.data.file,
      event.data.options,
    );
    self.postMessage({ result });
  } catch (error) {
    self.postMessage({
      error: error.message || "The image could not be optimized",
    });
  }
});
