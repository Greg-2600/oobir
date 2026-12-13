# Deploying OOBIR

OOBIR can deploy to a new AWS account or to the existing Azure k3s VM.
AWS is the default. Azure is selectable and is not used unless you ask for it.
Nothing in this repository creates cloud resources, and CI does not apply the
Terraform under `deploy/aws/terraform/`.

The host you planned is one Amazon Lightsail Linux instance in `us-east-1`:
2 vCPU, 2 GB RAM, 60 GB SSD, public IPv4 included, bundle `small_3_0` at
$12 a month. Confirm the bundle id and price with `aws lightsail get-bundles`
before you create it. An EC2 `t3.small` or `t3a.small` is a fallback and is
not what the workflow drives. The published image is linux/amd64 only and the
GHCR package is public, so the host does not need a pull secret.
For the ordered Azure to AWS move, see [docs/AWS_CUTOVER.md](docs/AWS_CUTOVER.md).

Measured memory on the current stack is about 430 MiB (app about 300 MiB,
TimescaleDB peak about 230 MiB, nginx and daily-sync small). A backtest can
reach about 1.2 GB. The bootstrap script adds a 2 GB swap file so that spike
fits on the 2 GB instance.

## What runs, and when

Workflow: `.github/workflows/deploy.yml`.

| Trigger | When it deploys |
| --- | --- |
| `workflow_dispatch` | You choose `target`. The default is `aws`. `azure` is the other choice. |
| Successful `Publish image` | Only if repository variable `DEPLOY_TARGET` is `aws` or `azure`. |
| Published GitHub release | Same `DEPLOY_TARGET` gate. |

If `DEPLOY_TARGET` is unset, automatic runs skip both jobs. GitHub may still
show a skipped workflow entry. No host is changed.

`dry_run` authenticates and prints the plan. It does not open port 22, SSH,
or call `az vm run-command`.

Deploys use GitHub Environments `aws-production` and `azure-production`.
Add required reviewers there so a deploy waits for your approval. The OIDC
trust is limited to those environment names, so a pull request job cannot
assume the role.

Automatic deploys use the deploy scripts on the default branch and the image
built by `Publish image` or the release tag. A manual run uses the scripts
from the ref you select.

## Repository variables

Create these as repository variables (Settings, Secrets and variables,
Actions, Variables). Do not put them in secrets. No GitHub Actions secret is
required. The kubeconfig stays on the Azure VM. Host passwords stay in
`/opt/oobir/.env`.

| Name | Used by | Example value |
| --- | --- | --- |
| `DEPLOY_TARGET` | Automatic deploys only | `aws`, `azure`, or leave unset |
| `AWS_DEPLOY_ROLE_ARN` | AWS | IAM role ARN from the Terraform output |
| `AWS_REGION` | AWS | `us-east-1` |
| `LIGHTSAIL_INSTANCE_NAME` | AWS | `oobir` |
| `AWS_DEPLOY_HOST` | AWS | Static IPv4, or a name that resolves to it |
| `AWS_SSH_USER` | AWS | `ubuntu` for the `ubuntu_24_04` blueprint |
| `OOBIR_DOMAIN` | Both | `oobir.westcountytech.com` |
| `AZURE_CLIENT_ID` | Azure | App registration client id |
| `AZURE_TENANT_ID` | Azure | Tenant id |
| `AZURE_SUBSCRIPTION_ID` | Azure | Subscription id |
| `AZURE_RESOURCE_GROUP` | Azure | Resource group of the existing VM |
| `AZURE_VM_NAME` | Azure | VM name (`netweather` today) |

`DEPLOY_TARGET` must be the lowercase word `aws` or `azure`. Any other value,
including empty, disables automatic deploys.

## AWS path

The workflow assumes the IAM role with GitHub OIDC. There are no long lived
AWS keys. It then:

1. Reads the Lightsail instance and checks `AWS_DEPLOY_HOST`.
2. Opens tcp/22 only to the runner address `/32`.
3. Calls `aws lightsail get-instance-access-details`. The JSON fields are
   `certKey` and `privateKey` (there is no `certificate` field). OpenSSH
   uses the private key plus `CertificateFile`.
4. Pipes one tarball through one SSH session and runs
   `deploy/aws/scripts/remote-deploy.sh`. It does not `scp` and then SSH,
   because the certificate expires quickly.
5. Closes tcp/22 in an `always()` step, including after failure or
   cancellation. That close removes port 22 for every CIDR, which is the
   steady state. Do not keep a standing port 22 rule. For a manual shell,
   open port 22 to your own IP, use a fresh access key, and close it again.
   The Lightsail console also has a browser SSH button.

On the host the script pulls `ghcr.io/greg-2600/oobir@sha256:...`, runs
`docker compose up -d`, and does not recreate Postgres if it is already
running. It never runs `docker compose down -v`. Health is
`http://127.0.0.1:2009/api/health` through nginx, with retries. If public DNS
for `OOBIR_DOMAIN` already points at this instance, it also checks
`https://OOBIR_DOMAIN/api/health` via the local Caddy listener. Failure rolls
the app, web, daily-sync, and Caddy images back to the previous digest and
leaves the Postgres volume in place. Success prints `deploy: OK`, installs
the 03:30 UTC dump cron, and keeps the last 3 `ghcr.io/greg-2600/oobir`
images.

### One time AWS setup

You create the account, then either apply `deploy/aws/terraform/` yourself
or create the same objects by hand. CI will not apply it.

1. In IAM, add an OIDC provider for
   `https://token.actions.githubusercontent.com` with audience
   `sts.amazonaws.com`.
2. Create a role that trusts that provider. The trust policy subject must be
   exactly `repo:Greg-2600/oobir:environment:aws-production`. Do not trust
   every branch or every environment.
3. Attach a policy that allows only these actions on this one instance:
   `lightsail:GetInstance`, `lightsail:GetInstanceAccessDetails`,
   `lightsail:GetInstancePortStates`, `lightsail:OpenInstancePublicPorts`,
   and `lightsail:CloseInstancePublicPorts`. The resource is the instance
   ARN, `arn:aws:lightsail:us-east-1:ACCOUNT:Instance/INSTANCE_NAME`.
   Some Lightsail actions reject ARN scoping. If AWS returns an authorization
   error that names resource-level permissions, change
   `lightsail_policy_scope` to `star` (Terraform) or set `Resource` to `"*"`.
   That choice is yours. The workflow does not widen the policy.
4. Create the Lightsail instance from blueprint `ubuntu_24_04` and bundle
   `small_3_0` in `us-east-1`, attach a static IP, and open tcp/80 and
   tcp/443 only. Leave tcp/22 closed. The default Lightsail key pair must
   stay in place so `get-instance-access-details` can mint a certificate.
5. From the Lightsail browser SSH session, copy
   `deploy/aws/scripts/bootstrap-host.sh` onto the box and run it as root.
   It installs Docker, the Compose plugin (v5.8.1, checksum pinned), a 2 GB
   swap file, and the dump cron. It does not install the SSM agent.
6. Create `/opt/oobir/.env` mode `600` with values for the names in
   `deploy/aws/.env.example`: `POSTGRES_PASSWORD`, `OOBIR_API_KEYS`, and
   optional `OOBIR_LLM_API_KEY`. The deploy never writes this file.
7. Create the GitHub environment `aws-production` with yourself as a required
   reviewer. Put the role ARN, region, instance name, static IP, SSH user,
   and domain in the repository variables above.

Copy this trust policy and replace `ACCOUNT`:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::ACCOUNT:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": "repo:Greg-2600/oobir:environment:aws-production"
        }
      }
    }
  ]
}
```

### SSM, documented only

Lightsail has no native Systems Manager, so the workflow does not call SSM.
If you later move to EC2 `t3.small` or `t3a.small`, the standard Amazon Linux
and Ubuntu AMIs include the SSM agent. Attach
`AmazonSSMManagedInstanceCore`, keep port 22 closed, and send the same remote
script with `aws ssm send-command` and document `AWS-RunShellScript`. That
needs a different IAM policy. Installing the agent on Lightsail also needs a
hybrid activation, which this workflow does not set up.

### Host layout

| Path | Contents |
| --- | --- |
| `/opt/oobir/docker-compose.yml` | Caddy, web, app, daily-sync, TimescaleDB |
| `/opt/oobir/Caddyfile` | HTTPS for `OOBIR_DOMAIN` |
| `/opt/oobir/.env` | Host secrets, mode 600 |
| `/opt/oobir/image.env` | Image digest and domain, rewritten each deploy |
| `/opt/oobir/db/init` | Schema scripts, applied only on an empty data volume |
| `/opt/oobir/backups` | `pg_dump` custom format, 14 day retention |
| `/etc/cron.d/oobir-pg-dump` | `30 3 * * *` UTC, same clock as the Azure CronJob |

Postgres is `timescale/timescaledb:latest-pg16` and has no published port.
Caddy owns ports 80 and 443. Web is on `127.0.0.1:2009` and the API is on
`127.0.0.1:2010` for health checks. AI stays off (`OOBIR_AI_ENABLED=false`)
so the 2 GB box does not run Ollama. daily-sync still runs at 18:00
`America/New_York`.

## Azure path

Select `target=azure`, or set `DEPLOY_TARGET=azure` for automatic deploys.
The job uses environment `azure-production` and `azure/login` with OIDC.
There is no client secret and no `AZURE_KUBECONFIG` secret.
The 2 GiB host uses the Docker Compose stack in
[deploy/azure-compose/README.md](deploy/azure-compose/README.md); the k3s
scripts stay for rollback.

Create an app registration and a federated credential:

| Field | Value |
| --- | --- |
| Subject | `repo:Greg-2600/oobir:environment:azure-production` |
| Audience | `api://AzureADTokenExchange` |

Assign the custom role in `deploy/azure/role.example.json` on the existing
VM or its resource group. Replace `SUBSCRIPTION_ID`. The role can read the VM
and run a command. It is not assigned by CI. Do not grant Contributor.

The workflow renders an overlay from `deploy/k8s/app.yaml`,
`daily-sync.yaml`, and `web.yaml`, with the new digest. It does not copy
Postgres, the backup CronJob, ingress, or storage. It sends one
`az vm run-command` (`RunShellScript`) that:

1. Copies `/root/oobir-deploy/overlay/kustomization.yaml` to
   `/root/oobir-overlay-backup-<timestamp>.yaml` when that file already exists.
   The host retention script reads `overlay/kustomization.yaml`.
2. Writes the new overlay to `/root/oobir-deploy/overlay/`.
3. Uses `kubectl` when that binary can see the `oobir` namespace, and
   otherwise `k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml`.
4. Runs `kubectl apply -k` and `kubectl set image` for `oobir-app`,
   `oobir-daily-sync`, and `oobir-web` only, then `rollout status`.
5. Checks `http://127.0.0.1:2009/api/health` inside the app container.
6. On failure, restores the previous overlay files and runs
   `kubectl rollout undo` on those three deployments. Postgres is not undone
   because it was not changed.

The namespace, Secret, Postgres volume, and ingress must already exist.
This workflow does not create them.

## Data migration

You do this by hand, once, after the Lightsail host is up and before you
change DNS. The workflow does not dump or restore data.

1. On the Azure VM, stop writers. Do not scale Postgres to zero and do not
   delete its PVC.

    ```bash
    k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n oobir \
      scale deployment/oobir-app deployment/oobir-daily-sync --replicas=0
    ```

2. Dump the live database. The Azure CronJob already writes the same custom
   format at 03:30 UTC if you would rather start from the newest file on the
   backup PVC.

    ```bash
    k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n oobir \
      exec deploy/oobir-postgres -c postgres -- \
      pg_dump -U oobir -d oobir -Fc > /root/oobir-migrate.dump
    ```

3. Copy `/root/oobir-migrate.dump` to the Lightsail host. Port 22 is closed,
   so open it to your IP for the copy and close it afterward, or use the
   Lightsail browser session.
4. On the new host, create `/opt/oobir/.env`, put the Compose file in place
   (a dry run does not do this; the first real deploy does, or copy
   `deploy/aws/` yourself), and start Postgres so the empty database exists.
   `image.env` can contain a placeholder digest until the first deploy,
   because Compose interpolates every service.

    ```bash
    cd /opt/oobir
    docker compose --env-file .env --env-file image.env up -d postgres
    docker compose --env-file .env --env-file image.env exec -T postgres \
      pg_restore -U oobir -d oobir --clean --if-exists --no-owner \
      < /root/oobir-migrate.dump
    ```

5. Run the GitHub deploy for `aws` so app, web, daily-sync, and Caddy start
   against that volume. Leave the Azure deployments at zero replicas until
   you are satisfied. Do not run daily-sync on both hosts at once.

## DNS cutover

You change DNS yourself. This repository does not.

1. Lower the TTL on `oobir.westcountytech.com` ahead of the cut.
2. Point the A record at the Lightsail static IPv4.
3. Wait until `dig +short oobir.westcountytech.com` shows that address.
4. Caddy completes the HTTP-01 challenge on port 80 and serves HTTPS.
5. Check `https://oobir.westcountytech.com/api/health`.
6. After that, a later AWS deploy treats public HTTPS failure as a reason to
   roll back, because DNS already points here.
7. When you no longer need the Azure copy, scale those workloads yourself.
   Do not delete the Azure Postgres PVC until you have a dump you trust.

## Terraform is not applied

`deploy/aws/terraform/` is a review copy of the instance, static IP, firewall
(80 and 443 only), OIDC provider, and deploy role. Applying it creates a real
$12 a month instance and an IAM role. Run `terraform plan` yourself, in the
new account, only after you intend to create those resources. Do not apply it
during a deploy: the firewall resource would close port 22 under an open
session.

Set `lightsail_policy_scope = "star"` only if you have decided ARN scoping
does not work.

## First manual checks

```bash
# From a checkout of this repo, after the variables and environments exist.
# GitHub UI: Actions, Deploy, Run workflow.
# target: aws
# image: ghcr.io/greg-2600/oobir@sha256:...   or a tag such as sha-<commit>
# dry_run: true
```

A dry run should assume the role, show the instance, and stop. A real run
should end with `deploy: OK` and port 22 closed. Repeat with `target: azure`
only when you still want the k3s cluster updated.
