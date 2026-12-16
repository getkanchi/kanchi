# Kanchi: Kubernetes Deployment Guide

Example manifests for one Kanchi instance in one namespace, with basic authentication, TLS on
the ingress and SQLite on a persistent volume.

---

## What these manifests set up, and why

- **One pod, `strategy: Recreate`.** Every Kanchi process consumes Celery events and runs
  database migrations at start-up. Two pods would store every event twice and race on
  migrations, and with SQLite they would share one database file. `Recreate` stops the old pod
  before the new one starts, so there is never a second one, even during a rollout.
- **SQLite on the volume.** `DATABASE_URL` defaults to `sqlite:////data/kanchi.db`, on the
  `kanchi-data` volume mounted at `/data`. Without it the database would live in the
  container and be lost on every restart.
- **Secrets in a `Secret`.** The broker URL (which contains the broker's credentials), the
  session signing secret and the password hash come from `kanchi-secret` through
  `secretKeyRef`, never from plain values in the Deployment.
- **Authentication on.** Basic authentication with a PBKDF2 password hash. Without
  authentication anyone who can reach Kanchi can read every task's arguments and results and
  rerun any task with arguments of their choosing (see "Authentication" in the main README).
- **TLS only.** The ingress terminates TLS with your certificate and redirects HTTP to HTTPS,
  so passwords and tokens never cross the network in clear text.
- **Restricted container.** Non-root user (10001), no privilege escalation, all capabilities
  dropped, read-only root filesystem (with an `emptyDir` at `/tmp`), the runtime's default
  seccomp profile, and no service account token.
- **Host check.** `ALLOWED_HOSTS` accepts the ingress host and `localhost` (the probes send
  `Host: localhost`, and `kubectl port-forward` uses it).
- **Client addresses.** `FORWARDED_ALLOW_IPS` names the ingress controller's pod network, so
  sign-in limits count per client instead of per ingress pod. Replace `{{YOUR_POD_CIDR}}`
  (for example `10.244.0.0/16`).

These templates have not been run against a cluster as part of their last change; check
`kubectl apply --dry-run=server` against yours before applying.

---

## Placeholders

The manifests use **placeholders** in double curly braces, for example
`{{YOUR_K8S_NAMESPACE}}`. Replace every one before applying.

### All files

- **`{{YOUR_K8S_NAMESPACE}}`**: the namespace Kanchi is deployed to.

### Deployment (`deploy.yml`)

- **`{{KANCHI_VERSION}}`**: the image tag to run, for example a released version. Avoid
  `latest`, which changes under you on every restart.
- **`{{YOUR_KANCHI_USER}}`**: user name for basic authentication.
- **`{{YOUR_KANCHI_HOST}}`**: the DNS name Kanchi is served under (also used for
  `ALLOWED_HOSTS` and `OAUTH_REDIRECT_BASE_URL`).
- **`{{YOUR_POD_CIDR}}`**: the cluster's pod network, where the ingress controller's
  requests come from (`FORWARDED_ALLOW_IPS`).
- To use PostgreSQL or MySQL instead of SQLite, add `DATABASE_URL` to `kanchi-secret` and
  replace the plain `DATABASE_URL` value with a `secretKeyRef`, for example
  `postgresql://user:pass@host:5432/kanchi` or `mysql+pymysql://user:pass@host:3306/kanchi`.
  The single-pod rule still applies.
- Optional: `KANCHI_ROOT_PATH` for a public path prefix such as `/kanchi`, and
  `NUXT_PUBLIC_API_URL`, `NUXT_PUBLIC_WS_URL`, `NUXT_PUBLIC_FRONTEND_URL` (defaults are
  same-origin and need no change).

### Secret (`secret.yml`)

- **`{{YOUR_CELERY_BROKER_URL}}`**: the Celery broker URL, credentials included.
- **`{{YOUR_SESSION_SECRET}}`**: a random secret, for example from `openssl rand -hex 32`.
  Without a fixed value every restart signs everyone out.
- **`{{YOUR_KANCHI_PASSWORD_HASH}}`**: the basic-auth password as
  `pbkdf2_sha256$<iterations>$<salt>$<base64 hash>`; the main README shows how to make one.

### Persistent Volume Claim (`pvc.yml`)

- **`{{YOUR_K8S_STORAGE_CLASS}}`**: the storage class. Remove the line to use the cluster's
  default. `ReadWriteOnce` is enough, since only one pod mounts the volume.

### Ingress (`ingress.yml`)

- **`{{YOUR_INGRESS_CONTROLLER_CLASS}}`**: the ingress class, for example `nginx`.
- **`{{YOUR_KANCHI_HOST}}`**: the DNS name, as in the Deployment.
- **`{{YOUR_TLS_SECRET_NAME}}`**: a `kubernetes.io/tls` Secret with the certificate for that
  host, for example one that cert-manager issues. The annotations are for ingress-nginx; adapt
  them for another controller.

---

## Deployment

1. Replace all placeholders.
2. Apply the manifests:

   ```bash
   kubectl apply -f secret.yml -f pvc.yml -f deploy.yml -f service.yml -f ingress.yml
   ```

3. Without an ingress, port-forward the service and open `http://localhost:8765/ui`:

   ```bash
   kubectl -n <namespace> port-forward service/kanchi 8765:8765
   ```

## Upgrading from the earlier manifests

- The broker URL moved from a plain value into `kanchi-secret` (`CELERY_BROKER_URL`), along with
  `SESSION_SECRET_KEY` and `BASIC_AUTH_PASSWORD_HASH`, which replaces the plain-text
  `BASIC_AUTH_PASSWORD`.
- `DATABASE_URL` now points at the volume. If your earlier pod ran without it, its SQLite
  database was inside the container and was not kept.
- The volume claim asks for `ReadWriteOnce`; an existing `ReadWriteMany` claim keeps working.
- If your nodes cannot run the image as user 10001 with a read-only root filesystem, relax the
  container `securityContext` and tell us what failed.
