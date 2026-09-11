from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PUBLISH_SCRIPT = Path(__file__).resolve().parents[1] / "publish.sh"
MOCK_CLI = r"""#!/usr/bin/env python3
import json
import os
import re
import shutil
import sys
from pathlib import Path

command = sys.argv[1:]
tool = Path(sys.argv[0]).name
with open(os.environ["FDX_PUBLISH_TEST_LOG"], "a") as log:
    log.write(json.dumps({"tool": tool, "args": command}) + "\n")
if tool == "docker":
    if command[0] == "login":
        sys.stdin.read()
    elif command[0] not in {"build", "push"}:
        raise SystemExit("Unexpected Docker call")
elif command[:2] == ["cloudformation", "describe-stacks"]:
    query = command[command.index("--query") + 1]
    key = re.search(r"OutputKey=='([^']+)'", query).group(1)
    outputs = {
        "ApiRepositoryUri": "example.invalid/api",
        "WebRepositoryUri": "example.invalid/web",
        "MlRepositoryUri": "example.invalid/ml",
        "MediaBucketName": "test-bucket",
        "AutoScalingGroupName": "test-group",
    }
    print(outputs[key])
elif command[:2] == ["ecr", "get-login-password"]:
    print("test-only-token")
elif command[:2] == ["ecr", "describe-images"]:
    print("None" if os.getenv("FDX_PUBLISH_INVALID_DIGEST") else "sha256:" + "a" * 64)
elif command[:2] == ["s3", "cp"]:
    source, target = command[2:4]
    if os.getenv("FDX_PUBLISH_FAIL_UPLOAD") and target.endswith("adaface-ir101-ms1mv2.onnx"):
        raise SystemExit("Simulated model upload failure")
    destination = Path(os.environ["FDX_PUBLISH_TEST_STORAGE"]) / target.removeprefix("s3://")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
elif command[:2] == ["autoscaling", "start-instance-refresh"]:
    print("{}")
else:
    raise SystemExit("Unexpected AWS call: " + repr(command))
"""


@unittest.skipUnless(shutil.which("jq"), "jq is required by the deployment publisher")
class PublishReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="fdx-publish-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        script = self.root / "deploy/aws/publish.sh"
        script.parent.mkdir(parents=True)
        shutil.copyfile(PUBLISH_SCRIPT, script)
        self.script = script
        verifier = self.root / "tools/verify_models.sh"
        verifier.parent.mkdir()
        verifier.write_text("#!/bin/sh\nexit 0\n")
        verifier.chmod(0o755)
        for path in (
            "face-processing/models/detection/retinaface-r50.onnx",
            "face-processing/models/recognition/adaface-ir101-ms1mv2.onnx",
            "compose.cloud.yml",
        ):
            asset = self.root / path
            asset.parent.mkdir(parents=True, exist_ok=True)
            asset.write_text("fixture")
        mock_bin = self.root / "mock-bin"
        mock_bin.mkdir()
        for tool in ("aws", "docker"):
            executable = mock_bin / tool
            executable.write_text(MOCK_CLI)
            executable.chmod(0o755)
        self.log = self.root / "calls.jsonl"
        self.storage = self.root / "storage"
        self.env = {
            **os.environ,
            "PATH": f"{mock_bin}{os.pathsep}{os.environ['PATH']}",
            "FDX_PUBLISH_TEST_LOG": str(self.log),
            "FDX_PUBLISH_TEST_STORAGE": str(self.storage),
        }
        self.current = self.storage / "test-bucket/deployments/current.json"
        self.current.parent.mkdir(parents=True)
        self.current.write_text('{"release_id":"previous-release"}')

    def publish(self, **environment):
        return subprocess.run(
            ["sh", str(self.script), "test-stack", "test-region"],
            env={**self.env, **environment},
            capture_output=True,
            text=True,
            check=False,
        )

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_publishes_complete_digest_pinned_release_before_refresh(self):
        result = self.publish()
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads(self.current.read_text())
        prefix = f"deployments/releases/{manifest['release_id']}"
        archived = self.storage / "test-bucket" / prefix / "release.json"
        self.assertEqual(json.loads(archived.read_text()), manifest)
        for field in ("api_image", "web_image", "ml_image"):
            self.assertRegex(manifest[field], r"@sha256:[0-9a-f]{64}$")
        for field in ("compose_key", "detector_key", "embedder_key"):
            self.assertTrue(manifest[field].startswith(prefix + "/"))
            self.assertTrue((self.storage / "test-bucket" / manifest[field]).exists())
        calls = self.calls()
        upload_calls = [call for call in calls if call["args"][:2] == ["s3", "cp"]]
        self.assertEqual(upload_calls[-1]["args"][3], "s3://test-bucket/deployments/current.json")
        self.assertEqual(calls[-1]["args"][:2], ["autoscaling", "start-instance-refresh"])
        self.assertIn("MinHealthyPercentage=100,MaxHealthyPercentage=200,InstanceWarmup=600", calls[-1]["args"])
        self.assertFalse(any(":latest" in argument for call in calls for argument in call["args"]))

    def test_failed_asset_upload_preserves_current_release_and_does_not_refresh(self):
        result = self.publish(FDX_PUBLISH_FAIL_UPLOAD="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(self.current.read_text())["release_id"], "previous-release")
        self.assertFalse(any(call["args"][:2] == ["autoscaling", "start-instance-refresh"] for call in self.calls()))

    def test_missing_digest_aborts_before_publishing_assets(self):
        result = self.publish(FDX_PUBLISH_INVALID_DIGEST="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(self.current.read_text())["release_id"], "previous-release")
        self.assertFalse(any(call["args"][:2] == ["s3", "cp"] for call in self.calls()))


if __name__ == "__main__":
    unittest.main()
