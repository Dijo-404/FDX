# AWS deployment

`platform.yml` defines FDX's AWS runtime: a two-AZ VPC, HTTPS Application Load Balancer, EC2 Auto Scaling, encrypted Multi-AZ RDS PostgreSQL, TLS ElastiCache Redis, TLS MSK Kafka, private/versioned S3, immutable ECR repositories, SES identity, Secrets Manager, instance-role IAM, SSM, and scheduled retention.

The default application capacity is one CPU host, scaling to four. A single NAT gateway serves both private subnets. Those defaults are an initial capacity configuration; assess availability requirements, AZ failure behavior, resource quotas, and measured event throughput before launch.

## Prerequisites

Install AWS CLI v2, Docker, and `jq`; configure your AWS account/region; run `./tools/fetch_models.sh` to download both ONNX models; and run `./tools/verify_models.sh`. Obtain an ACM certificate in the deployment region and arrange DNS for the public HTTPS origin. SES must permit mail to your intended recipients, and the sender identity must be verified.

```sh
./deploy/aws/deploy.sh \
  --domain-url https://fdx.example.com \
  --certificate-arn arn:aws:acm:ap-south-1:123456789012:certificate/example \
  --email-from noreply@example.com \
  --admin-email admin@example.com
```

This command provisions AWS resources and incurs their charges. It validates local model checksums before creating infrastructure, deploys the template, then publishes application assets and starts instance replacement. Verify the sender when SES sends its confirmation message, and point the application hostname to the `LoadBalancerDnsName` stack output.

Use Secrets Manager for the generated administrator and application secrets; bootstrap writes `/opt/fdx/.env` with owner-only permissions. Mounted model directories remain readable by the unprivileged inference user. Instance metadata requires IMDSv2 with a hop limit of two so container SDKs can obtain instance-role credentials. This follows [AWS's container metadata guidance](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/configuring-IMDS-new-instances.html).

The generated PostgreSQL connection requires TLS. For custom deployments requiring certificate identity verification, supply the RDS CA trust bundle and use a `verify-full` connection configuration.

## Publishing a release

After infrastructure exists:

```sh
./deploy/aws/publish.sh fdx-production ap-south-1
```

If upgrading an older stack that used `:latest` and shared deployment keys, run `deploy.sh` first to update its launch template to the release-manifest bootstrap.

Each publish creates a unique release ID and performs these steps:

1. Verify the local model checksums and build/push API, web, and CPU ML images under immutable release tags.
2. Resolve and validate each ECR image digest.
3. Upload Compose and both models under `deployments/releases/<release-id>/` in the private bucket.
4. Save `release.json` with image digests and matching artifact keys.
5. Publish that completed manifest as `deployments/current.json`.
6. Start an Auto Scaling refresh with minimum healthy capacity `100%`, maximum `200%`, and a `600` second warmup.

```mermaid
flowchart LR
    Build["Build and push release images"] --> Digests["Resolve immutable digests"]
    Digests --> Upload["Upload versioned models and Compose"]
    Upload --> Manifest["Write release manifest"]
    Manifest --> Current["Update current.json"]
    Current --> Refresh["Launch replacement hosts"]
    Refresh --> Healthy["Wait for health and warmup"]
    Healthy --> Retire["Retire old hosts"]
```

Hosts download `current.json` once, then use only that manifest's artifact keys and image digests. A failed image or artifact upload leaves the previous pointer in place. A failed refresh can leave the new pointer published while existing hosts still run the previous release; inspect both the refresh state and host manifests before retrying.

The refresh allows temporary extra capacity to bring replacements up before terminating old hosts, following [AWS instance-refresh behavior](https://docs.aws.amazon.com/autoscaling/ec2/userguide/instance-refresh-overview.html). It still depends on capacity, health probes, successful migrations, and backwards-compatible application/schema changes. The publish command starts the refresh; it does not wait for a completed rollout or prove application readiness.

Monitor the refresh in the Auto Scaling console or with `aws autoscaling describe-instance-refreshes`. Use SSM to inspect `/opt/fdx/release.json`, Docker health, and API/worker/inference logs on replacement hosts. Complete the live acceptance workflow before promoting the release operationally.

Run offline release-publication regressions without AWS access:

```sh
python -m unittest discover -s deploy/aws/tests
```

## Rollback and recovery

Retain the previous release manifest, image digests, and model objects for your rollback window. Avoid simultaneous publish/rollback operations. After checking database-schema compatibility, restore a known release pointer and start another instance refresh:

```sh
aws s3 cp \
  s3://YOUR_MEDIA_BUCKET/deployments/releases/YOUR_RELEASE_ID/release.json \
  s3://YOUR_MEDIA_BUCKET/deployments/current.json \
  --region ap-south-1
aws autoscaling start-instance-refresh \
  --auto-scaling-group-name YOUR_AUTO_SCALING_GROUP \
  --preferences MinHealthyPercentage=100,MaxHealthyPercentage=200,InstanceWarmup=600 \
  --region ap-south-1
```

Image rollback does not undo Alembic migrations. Restore database/object backups or apply a corrective migration when the previous application cannot run on the migrated schema. API startup serializes migrations through a PostgreSQL advisory lock; workers wait for API readiness and do not run migrations themselves.

RDS backups are retained for 14 days. Deletion protection is enabled, and replacement/deletion preserves a final snapshot. Test restoration into an isolated database, including the ability to access matching S3 object versions. Disable deletion protection explicitly before intentional stack deletion.

Application retention removes live event data through the worker, triggered daily by EventBridge/Lambda and SSM. Check SSM command completion, not just Lambda invocation. S3 noncurrent event-object versions expire after 30 days. The separate S3 lifecycle archives at `ArchiveAfterDays` (default `90`) and expires current event objects at `DeleteAfterDays` (default `365`). Align those limits with application retention and deletion commitments. Release assets are outside the event-media lifecycle; prune old releases only after their recovery window closes.

## Operational boundaries

- Configure centralized logs, dashboards, and alerts; Compose rotates local logs to bound disk usage.
- `/health/ready` checks API/database readiness. Validate inference, managed dependencies, and real email separately with the acceptance tools.
- Count per-process database pools across every replica, and provision temporary disk for concurrent ZIP exports.
- The provided publisher and launch template use CPU inference. A GPU deployment needs an NVIDIA host, the GPU image, and `compose.gpu.yml`; changing `FDX_DEVICE` alone is insufficient.
- Outbound SES support does not configure a native provider webhook adapter. The application expects its documented HMAC webhook contract; forwarding provider events requires a compatible authenticated adapter.
