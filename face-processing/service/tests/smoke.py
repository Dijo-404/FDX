import io
import math
import unittest
from unittest.mock import patch

import app as service


class FaceServiceSmokeTests(unittest.TestCase):
    def setUp(self):
        self.client = service.app.test_client()

    def test_models_report_ready(self):
        response = self.client.get("/healthcheck")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json["detector"]["ready"])
        self.assertTrue(response.json["recognizer"]["ready"])

    def test_real_face_produces_finite_normalized_embedding(self):
        with service.WARMUP_IMAGE.open("rb") as photo:
            response = self.client.post(
                "/find_faces?face_plugins=calculator&limit=1&det_prob_threshold=0.6",
                data={"file": (photo, "face.jpg")},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json["result"]), 1)
        embedding = response.json["result"][0]["embedding"]
        self.assertEqual(len(embedding), 512)
        self.assertTrue(all(math.isfinite(value) for value in embedding))
        self.assertAlmostEqual(sum(value * value for value in embedding), 1.0, places=5)
        landmarks = response.json["result"][0]["landmarks"]
        self.assertEqual(set(landmarks), {"left_eye", "right_eye", "nose", "left_mouth", "right_mouth"})
        self.assertTrue(all(math.isfinite(value) for point in landmarks.values() for value in point.values()))

    def test_invalid_requests_are_rejected(self):
        for query in ["limit=-1", "det_prob_threshold=nan", "input_mode=invalid"]:
            with self.subTest(query=query):
                self.assertEqual(self.client.post(f"/find_faces?{query}").status_code, 400)
        for content in [b"", b"not-an-image"]:
            with self.subTest(content=content):
                response = self.client.post("/find_faces", data={"file": (io.BytesIO(content), "bad.jpg")})
                self.assertEqual(response.status_code, 400)

    def test_photo_larger_than_one_read_chunk_is_accepted(self):
        # Trailing newlines make the multipart parser carry bytes between chunks, as real photos do.
        photo = service.WARMUP_IMAGE.read_bytes() + b"\r\n" * 512 * 1024
        response = self.client.post("/find_faces?limit=1", data={"file": (io.BytesIO(photo), "face.jpg")})
        self.assertEqual(response.status_code, 200)

    def test_upload_limit_is_enforced(self):
        with patch.object(service, "MAX_MEDIA_FILE_BYTES", 4):
            response = self.client.post("/find_faces", data={"file": (io.BytesIO(b"oversized"), "large.jpg")})
        self.assertEqual(response.status_code, 413)

    def test_internal_errors_do_not_expose_details(self):
        with (
            patch.object(service, "_read_uploaded_image", side_effect=RuntimeError("private-path/credentials")),
            patch.object(service.app.logger, "exception"),
        ):
            response = self.client.post("/find_faces")
        self.assertEqual(response.status_code, 500)
        self.assertNotIn(b"private-path", response.data)


if __name__ == "__main__":
    unittest.main()
