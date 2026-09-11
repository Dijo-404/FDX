# Deployment types

FDX has two intentionally separate deployment types.

| Type  | Compose file        | Intended use                               | Dependencies                                                                               |
| ----- | ------------------- | ------------------------------------------ | ------------------------------------------------------------------------------------------ |
| Local | `compose.local.yml` | Development, acceptance testing, and demos | Docker only; all data and messaging services run locally                                   |
| Cloud | `compose.cloud.yml` | Production                                 | Prebuilt images plus managed PostgreSQL, Redis, Kafka, S3, SES, TLS, and secret management |

## Local/test/demo

From the repository root:

```sh
./run-platform.sh
```

The command creates `.env` with random local credentials on first use, builds every application image, and starts the complete stack. Only the web UI is published, on the loopback interface at `http://127.0.0.1:8080` by default. Persistent data remains in Docker volumes.

Stop the stack without deleting its data:

```sh
./stop-platform.sh
```

Use the explicit Compose file for other local operations:

```sh
docker compose --env-file .env -f compose.local.yml logs -f
docker compose --env-file .env -f compose.local.yml ps
```

## Cloud/production

The production runtime deliberately contains no local PostgreSQL, Redis, or Kafka container and has no local-storage or development-email fallback. Required production settings fail Compose validation when missing.

AWS is the supported cloud implementation. It provisions the managed dependencies and generates the runtime environment from Secrets Manager:

```sh
./deploy/aws/deploy.sh \
  --domain-url https://fdx.example.com \
  --certificate-arn arn:aws:acm:ap-south-1:123456789012:certificate/example \
  --email-from noreply@example.com
```

For a different cloud provider, provide the contract in `cloud.env.example`, mount both ONNX models at `/opt/fdx/face-processing/models`, and run:

```sh
docker compose --env-file /secure/path/fdx-production.env -f compose.cloud.yml up -d
```

## Capacity and delivery controls

`DB_POOL_SIZE` and `DB_MAX_OVERFLOW` bound connections per API or worker process. With the defaults, each process can use up to ten connections. Count every replica and leave database capacity for migrations, operations, and other clients. Migrations and initial account creation use PostgreSQL advisory locks to serialize replica startup. Nginx resolves changed API service addresses without a proxy restart, and AWS replacement uses `/health/ready`.

`WORKER_CONCURRENCY` bounds photo jobs per worker process; `ML_INFERENCE_THREADS` bounds CPU inference threads. Image decoding is serialized within each inference process, with byte and pixel limits. CPU and GPU inference containers run as an unprivileged user. GPU deployment still requires a compatible NVIDIA host and a separate GPU image.

Gallery ZIPs are built on temporary disk and streamed through local storage or S3. Provision temporary disk for the largest export multiplied by concurrent export workers, in addition to application storage. Benchmark representative event sizes and face density before increasing replica or worker counts.

Gallery emails are queued durably after the event's approval and completion gates pass. Starting new uploads or processing pauses queued delivery until those gates pass again. The local outbox never sends external email. Resend retries use a stable idempotency key; its provider deduplication window is finite. SES can still duplicate an email if the provider accepts it and the worker crashes before recording success. A sent status records provider acceptance, not confirmed inbox receipt.

The email webhook endpoints use the application's HMAC signature contract. Native SES SNS and Resend webhook signatures need an authenticated forwarding adapter; do not assume direct provider callbacks are configured merely because outbound sending works.

## GPU runtime

Use an NVIDIA host with compatible drivers and NVIDIA Container Toolkit. Set `ML_IMAGE` to an image built from `face-processing/service/Dockerfile.gpu`, then include the device-reservation overlay:

```sh
docker compose --env-file /secure/path/fdx-production.env \
  -f compose.cloud.yml -f compose.gpu.yml up -d
```

The overlay reserves one GPU and selects CUDA. The CPU image does not include the GPU execution provider. The supplied AWS publisher and launch template use CPU inference by default.

## Release consistency and validation

AWS publishing stores each release's Compose file and model artifacts under a unique prefix and records immutable ECR image digests in a release manifest. Only after every asset has uploaded does it update `deployments/current.json`; replacement hosts use that manifest throughout bootstrap. See [the AWS runbook](aws/README.md) for rollout monitoring and rollback.

Production configuration requires a JWT secret of at least 32 characters, an administrator password of at least 12 characters, a public HTTPS frontend origin, a real email provider, and an email webhook secret of at least 32 characters. The cloud runtime selects S3 and SES and requires a bucket and verified sender. These checks reject incomplete startup settings; validate actual provider connectivity and permissions in staging.

Cloud container logs rotate with a 20 MB limit across five files per container. Send logs to a durable collector if they must survive host replacement. The root README describes backup consistency, model-version changes, and release validation.

## Proxy trust and client addresses

Local NGINX trusts no incoming forwarding headers. For cloud ingress, set `TRUSTED_PROXY_CIDRS` to a comma- or space-separated list of the exact proxy IP addresses/CIDRs that can connect to NGINX. The AWS bootstrap supplies its two ALB subnet CIDRs, and the application security group accepts port 8080 only from the ALB security group.

A trusted ingress must append the real client address to `X-Forwarded-For` and replace `X-Forwarded-Proto` with `http` or `https`. NGINX uses the last appended address, ignores preceding client-supplied addresses, strips the RFC `Forwarded` header, and sends the API a single resolved client address. HTTPS is preserved only when reported by a trusted proxy. Untrusted or malformed protocol headers fall back to the connection's actual scheme. This follows [NGINX's nonrecursive real-IP semantics](https://nginx.org/en/docs/http/ngx_http_realip_module.html).

The API has no published port in either Compose deployment. Within that private Docker application network, `FORWARDED_ALLOW_IPS=*` allows Uvicorn to consume NGINX's sanitized address/protocol. The standalone API image retains Uvicorn's loopback trust default. If you expose the API directly or share its network with untrusted workloads, replace the wildcard with the specific NGINX addresses/networks and enforce network isolation. Never use a public ingress CIDR such as `0.0.0.0/0` as an NGINX trusted proxy.

Run `make test-proxy` to verify untrusted-header rejection, trusted client/protocol resolution, forwarding-chain removal, and invalid proxy configuration rejection against the built web image.
