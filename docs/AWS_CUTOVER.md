# AWS cutover runbook

This runbook moves OOBIR from the Azure k3s VM at `oobir.westcountytech.com`
to one AWS Lightsail 2 GB instance in `us-east-1`. It starts with a new AWS
account and ends with DNS on AWS. Host layout, workflow behaviour, and image
details are in [DEPLOY.md](../DEPLOY.md); this page is the order of operations
and the checks between steps.

The admin box is the machine that runs Terraform and the AWS CLI. It is not the
Lightsail host.

## 1. Prerequisites and who does what

Install on the admin box: AWS CLI v2, Terraform 1.5 or newer, `git`, `ssh`,
`dig`, and `curl`. Have a checkout of this repository, access to the Azure VM,
and access to the GoDaddy DNS zone for `westcountytech.com`. Operator below
means anyone Greg asks to run commands; every Greg-only step stays with him.

No AWS access key, secret key, session token, password, or API key goes into
chat, git, a GitHub Actions secret, or a shell transcript. The GitHub OIDC role
means CI needs no stored AWS credential.

| Task | Who | Notes |
| ---- | --- | ----- |
| Create the AWS account | Greg only | His email and card; do not share the password. |
| Enable root account MFA | Greg only | Do this before any other IAM work. |
| Choose how the admin box and the Lightsail box sign in | Greg only | Identity Center or a dedicated IAM user for the admin box; browser SSH or the account key pair for Lightsail. See sections 2 and 6. |
| Create or grant the scoped IAM permission set | Greg only | It can create IAM roles, so it is sensitive. |
| Build the Terraform plan | Operator | Read-only until Greg approves. |
| Approve and run `terraform apply` | Greg approves, operator may run | Only the saved plan that was reviewed. |
| Create the GitHub environment and variables | Greg only | Repository admin rights needed. |
| Put secret values into `/opt/oobir/.env` | Greg, or a transfer he approves | Never printed, never committed. |
| Run the database migration | Operator with Greg's OK | Greg supplies the secret values. |
| Change DNS at GoDaddy | Greg only | The zone is his. |
| Retire Azure or delete its data | Greg only | Not part of this runbook. |

## 2. Minimal IAM setup for the admin box

Terraform creates a Lightsail instance, a static IP, a firewall, one OIDC
provider, and one IAM role. It does not need account-wide administrator access.
Use IAM Identity Center when the account offers it.

1. In IAM Identity Center, create a permission set named `oobir-terraform`.
   Allow Lightsail management and only the IAM actions Terraform needs: create,
   read, and delete the GitHub OIDC provider, and create, read, update, and
   delete the role `oobir-github-deploy` and its inline policy. Assign the set
   to Greg's Identity Center user for this AWS account. Do not attach
   `AdministratorAccess`, `PowerUserAccess`, or any other broad managed
   policy. Only Greg creates it.
2. On the admin box, configure the profile and sign in.

   ```bash
   aws configure sso --profile oobir
   aws sso login --profile oobir
   export AWS_PROFILE=oobir
   aws sts get-caller-identity
   ```

   Use `us-east-1` as the SSO region, the account id from Greg, and the
   `oobir-terraform` permission set. This writes `~/.aws/config`, outside git.
3. Alternative: Greg creates the IAM user `oobir-terraform` used only for
   Terraform, with MFA enabled, attaches the same scoped policy, and creates
   one access key for it. On the admin box run
   `aws configure --profile oobir-terraform` and type the key at the prompts.
   The key stays in `~/.aws/credentials` with mode `600`, outside the
   repository. Never echo it, print it, or paste it into chat.
4. Verify the caller before touching Terraform. With Identity Center the ARN
   is an assumed role; with the IAM user it is
   `arn:aws:iam::ACCOUNT:user/oobir-terraform`. The account id is not a secret.

   ```bash
   aws sts get-caller-identity
   ```

The scoped policy can start from this shape and replace `ACCOUNT`. Lightsail
has limited resource-level authorization for create and delete, so the sample
grants the Lightsail namespace but no other service. If a later plan reports
that a Lightsail action does not support resource scoping, stop and ask Greg
before widening anything.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "Lightsail",
      "Effect": "Allow",
      "Action": "lightsail:*",
      "Resource": "*"
    },
    {
      "Sid": "GithubOidcProvider",
      "Effect": "Allow",
      "Action": [
        "iam:CreateOpenIDConnectProvider",
        "iam:GetOpenIDConnectProvider",
        "iam:DeleteOpenIDConnectProvider"
      ],
      "Resource": "arn:aws:iam::ACCOUNT:oidc-provider/token.actions.githubusercontent.com"
    },
    {
      "Sid": "DeployRole",
      "Effect": "Allow",
      "Action": [
        "iam:CreateRole",
        "iam:GetRole",
        "iam:UpdateAssumeRolePolicy",
        "iam:PutRolePolicy",
        "iam:GetRolePolicy",
        "iam:DeleteRolePolicy",
        "iam:DeleteRole",
        "iam:TagRole"
      ],
      "Resource": "arn:aws:iam::ACCOUNT:role/oobir-github-deploy"
    }
  ]
}
```

## 3. GitHub OIDC deploy role

The Terraform in `deploy/aws/terraform` creates this role. Do not create it by
hand unless Greg asks for that instead.

- OIDC provider `token.actions.githubusercontent.com` with audience
  `sts.amazonaws.com`.
- Role `oobir-github-deploy`.
- Trust limited to the subject
  `repo:Greg-2600/oobir:environment:aws-production`. No branch, pull request,
  or other environment can assume it.
- Inline policy `oobir-lightsail-deploy` with only `lightsail:GetInstance`,
  `lightsail:GetInstanceAccessDetails`, `lightsail:GetInstancePortStates`,
  `lightsail:OpenInstancePublicPorts`, and
  `lightsail:CloseInstancePublicPorts` on the instance ARN, or on `*` when
  `lightsail_policy_scope = "star"`.

The value for `AWS_DEPLOY_ROLE_ARN` is `terraform output deploy_role_arn`.
`aws-actions/configure-aws-credentials` assumes it with a short-lived token.

## 4. Terraform

Run from the repository checkout on the admin box, using the AWS profile from
section 2 in this shell. If an Identity Center session expired, run
`aws sso login --profile oobir` first. Do not apply from the Lightsail host,
and never apply during a deploy:
the firewall resource would close port 22 under an open session.

1. Confirm the plan and price before writing state.

   ```bash
   cd deploy/aws/terraform
   aws lightsail get-bundles --region us-east-1 \
     --query "bundles[?bundleId=='small_3_0'].[bundleId,price,ramSizeInGb]" \
     --output table
   aws lightsail get-regions --include-availability-zones --region us-east-1 \
     --query "regions[?name=='us-east-1'].availabilityZones[].[zoneName,state]" \
     --output table
   ```

2. Initialise and save a plan. This does not create anything.

   ```bash
   terraform init
   terraform plan -out=tfplan
   ```

3. Review the plan with Greg. A clean plan adds seven resources: instance
   `oobir` (`ubuntu_24_04`, `small_3_0`, `us-east-1a`), static IP `oobir-ip`
   and its attachment, public ports 80 and 443 only, the OIDC provider, and
   role `oobir-github-deploy` with its inline policy. No port 22 and no other
   region. Stop if the bundle, zone, repository subject, or environment
   differs from the expected values.
4. After Greg approves the reviewed plan, apply that exact file. Do not re-plan
   between review and apply; a new plan needs a new review.

   ```bash
   terraform apply tfplan
   terraform output
   ```

   The cost is about $12 a month for the instance. The static IP is free while
   attached. There is no load balancer or NAT gateway. `terraform destroy`
   deletes the instance and its disk, so it is not a rollback tool after data
   lives here. Terraform state stays on the admin box; the local
   `deploy/aws/terraform/.gitignore` excludes `.terraform/` and `*.tfstate`.

5. Record the outputs. `deploy_role_arn`, `instance_name`, `static_ip`,
   `ssh_user` (`ubuntu`), and `account_id` are not secrets, but do not commit
   the state file.

## 5. GitHub configuration, names only

Set these as repository variables under Settings, Secrets and variables,
Actions, Variables. Use values from `terraform output`. No GitHub Actions
secret is needed.

| Repository variable | Value |
| ------------------- | ----- |
| `AWS_DEPLOY_ROLE_ARN` | `deploy_role_arn` output |
| `AWS_REGION` | `us-east-1` |
| `LIGHTSAIL_INSTANCE_NAME` | `instance_name` output, normally `oobir` |
| `AWS_DEPLOY_HOST` | `static_ip` output |
| `AWS_SSH_USER` | `ssh_user` output, normally `ubuntu` |
| `OOBIR_DOMAIN` | `oobir.westcountytech.com` |
| `DEPLOY_TARGET` | Leave unset for now. Set to `aws` only after cutover is proven. |

Create the environment `aws-production` with Greg as required reviewer. The
workflow uses that environment, and the OIDC trust names it. Leave
`DEPLOY_TARGET` unset so a successful image publish or release cannot deploy
automatically before the manual checks.

## 6. Host bootstrap

Use the Lightsail console browser SSH, which needs no key on the admin box and
works while port 22 is closed. The session lands as `ubuntu` with passwordless
sudo. Greg chooses whether to use browser SSH or download the account's default
key pair for later `scp` work; never commit or print that private key.

1. Install the host packages. The repository is public, so clone it on the box
   and run the bootstrap script as root. The script is idempotent.

   ```bash
   git clone https://github.com/Greg-2600/oobir.git
   cd oobir
   sudo bash deploy/aws/scripts/bootstrap-host.sh
   ```

   It checks for x86_64, installs Docker, the pinned Compose v5.8.1 plugin, a
   2 GB swap file, `cron`, `/opt/oobir` directories, and the 03:30 UTC dump
   cron when `pg-dump.sh` sits beside it. It does not install an SSM agent.
2. Create the host environment file with the names from
   `deploy/aws/.env.example`, mode `600`. Do not print the values.

   ```bash
   sudo install -m 600 /dev/null /opt/oobir/.env
   sudoedit /opt/oobir/.env
   ```

   ```text
   POSTGRES_PASSWORD
   OOBIR_API_KEYS
   OOBIR_LLM_API_KEY
   ```

   On the host, each name gets its value after an equals sign on its own line.
   Set `POSTGRES_PASSWORD` to a new local value. Reuse the existing
   `OOBIR_API_KEYS` from Azure so current API clients keep working; it is the
   same name in the Kubernetes Secret `oobir-secrets` in namespace `oobir`.
   `OOBIR_LLM_API_KEY` stays empty because AI is off on the 2 GB host. Secret
   values are moved by Greg, or by a method he approves, directly between
   systems. They are never printed, pasted into chat, or committed. Azure
   secret values live only in the `oobir-secrets` Secret, not in git or this
   repository. The deploy rewrites `image.env` only; it never writes `.env`.
3. Confirm the file is private and its required values are non-empty without
   displaying them.

   ```bash
   sudo stat -c '%a %n' /opt/oobir/.env
   sudo grep -c '^POSTGRES_PASSWORD=.\+' /opt/oobir/.env
   sudo grep -c '^OOBIR_API_KEYS=.\+' /opt/oobir/.env
   ```

## 7. First deploy

Use the manual workflow before DNS, with the host empty of real data. The
workflow's local health check is the gate until DNS points at the new host.

1. In GitHub, open Actions, Deploy, Run workflow. Choose `target: aws`, enter a
   known-good image digest from the latest successful Publish image run, and
   set `dry_run: true`. Leaving the image blank resolves to `sha-<commit>` and
   fails if that commit has no published image.
2. Confirm the dry run prints the instance, static IP, image, and
   `Dry run: port 22 stays closed and the host is not changed.` It must not
   open port 22 or change the host.
3. Approve the `aws-production` environment and run again with `dry_run: false`
   and the same image. On success the log ends with `deploy: OK`; on failure
   the script rolls the app, web, daily-sync, and Caddy images back and leaves
   Postgres in place.
4. Confirm port 22 is closed. Once the workflow opened 22, the close step runs
   even after a failed or cancelled deploy. Expect 80 and 443 `Open`, and 22
   absent or `Closed`.

   ```bash
   aws lightsail get-instance-port-states --region us-east-1 \
     --instance-name oobir --output table
   ```

The first deploy starts the app, web, daily-sync, and Caddy against an empty
Postgres volume. Do not point DNS at the host yet. Stop the AWS daily-sync
until the migration is complete, so the Azure scheduler remains the only
writer:

```bash
cd /opt/oobir
docker compose --env-file .env --env-file image.env stop daily-sync
```

## 8. Postgres data migration from Azure

This is the manual sequence in the Data migration section of
[DEPLOY.md](../DEPLOY.md#data-migration). Do it after the first AWS deploy and
before DNS cutover. Do not start daily-sync on both hosts at once.

1. On the Azure VM, record the current replica counts, then stop the writers.
   Leave Postgres running. Do not scale Postgres to zero and do not delete its
   PVC.

   ```bash
   k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n oobir \
     get deployment oobir-app oobir-daily-sync oobir-web
   k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n oobir \
     scale deployment/oobir-app deployment/oobir-daily-sync --replicas=0
   ```

2. From a root shell on the Azure VM, take a custom-format dump and a row
   count snapshot from the source. The
   existing Azure CronJob writes the same format at 03:30 UTC if the newest
   backup file is preferred.

   ```bash
   k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n oobir \
     exec deploy/oobir-postgres -c postgres -- \
     pg_dump -U oobir -d oobir -Fc > /root/oobir-migrate.dump

   k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n oobir \
     exec deploy/oobir-postgres -c postgres -- \
     psql -U oobir -d oobir -Atc "select 'price_history', count(*) from price_history union all select 'fundamentals', count(*) from fundamentals union all select 'technical_indicators', count(*) from technical_indicators order by 1;"
   ```

   Save the three counts. They are the comparison baseline.

3. Copy the dump to the Lightsail host. Port 22 is closed, so open it only to
   the admin box's public IPv4 `/32` in the Lightsail networking tab, copy with
   the account's default key pair, then close port 22 again. A direct copy from
   the Azure VM is also fine if Greg approves that path.

   ```bash
   scp <azure-user>@130.131.120.88:/root/oobir-migrate.dump .
   scp -i <lightsail-default-key>.pem oobir-migrate.dump ubuntu@<LIGHTSAIL_IP>:/tmp/
   ```

   Run the first copy as a user that can read `/root`, or move the dump to a
   readable path first. This is the one step that needs the Lightsail default
   key pair; Greg downloads it from the console if he has not already. Delete
   the local copy when done. The dump holds data,
   not credentials, but treat it as sensitive.

4. On the Lightsail host, stop the AWS writers, restore over the empty schema,
   then restart them. `--clean --if-exists` replaces the schema the first
   deploy created; `--no-owner` keeps ownership with `oobir`.

   ```bash
   cd /opt/oobir
   docker compose --env-file .env --env-file image.env stop app daily-sync
   docker compose --env-file .env --env-file image.env exec -T postgres \
     pg_restore -U oobir -d oobir --clean --if-exists --no-owner \
     < /tmp/oobir-migrate.dump
   docker compose --env-file .env --env-file image.env start app daily-sync
   ```

5. Compare row counts on the target with the source snapshot. The numbers must
   match. If they do not, stop and investigate before DNS.

   ```bash
   docker compose --env-file .env --env-file image.env exec -T postgres \
     psql -U oobir -d oobir -Atc "select 'price_history', count(*) from price_history union all select 'fundamentals', count(*) from fundamentals union all select 'technical_indicators', count(*) from technical_indicators order by 1;"
   ```

6. Leave the Azure deployments at zero replicas until the cutover is proven.
   Keep the Azure Postgres PVC `oobir-postgres-data` and its data intact. Do
   not delete the Azure PVC at any point in this runbook.

## 9. Smoke test before DNS

Caddy cannot complete the HTTP-01 challenge and obtain a certificate until
`oobir.westcountytech.com` resolves to the Lightsail static IP. A 443 test
before DNS therefore fails during TLS setup, not because the stack is down.

1. On the Lightsail host through the browser SSH, check the local health path.
   This is the same `127.0.0.1:2009/api/health` gate the deploy script uses,
   served by nginx.

   ```bash
   curl -fsS http://127.0.0.1:2009/api/health
   curl -fsS http://127.0.0.1:2010/api/health
   ```

   The first is the web container, the second is the app container's published
   loopback port. Either may be used; the web path is the deploy gate.

2. Check that Caddy is listening on port 80 through the public address. Before
   a certificate exists, expect a redirect status such as 308 rather than a
   connection refusal.

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' \
     --resolve oobir.westcountytech.com:80:<LIGHTSAIL_IP> \
     http://oobir.westcountytech.com/
   ```

3. Run the 443 command that will be used again after DNS. Before DNS it should
   fail the certificate check; after cutover it must return the health JSON.

   ```bash
   curl -sS --resolve oobir.westcountytech.com:443:<LIGHTSAIL_IP> \
     https://oobir.westcountytech.com/api/health
   ```

Do not change DNS until the local health check passes and the row counts match.

## 10. DNS cutover

DNS for `westcountytech.com` is hosted at GoDaddy with nameservers
`ns47.domaincontrol.com` and `ns48.domaincontrol.com`. Only Greg changes the
zone.

1. At least 24 hours before the cut (or one old TTL, whichever is longer),
   lower the TTL on the `oobir` A record to 600 seconds in the GoDaddy DNS
   panel. Do not change the record yet.
2. Change the `oobir` A record to the Lightsail static IP. Remove any stale A or
   AAAA records for the same name. Keep the zone's other records untouched.
3. Verify the change against both GoDaddy nameservers and the resolver.

   ```bash
   dig +short oobir.westcountytech.com
   dig +short @ns47.domaincontrol.com oobir.westcountytech.com
   dig +short @ns48.domaincontrol.com oobir.westcountytech.com
   ```

4. Wait for Caddy to complete the HTTP-01 challenge and serve HTTPS. Watch the
   certificate issuance on the host with `docker logs oobir-caddy`; no secret
   is printed there.
5. Check public HTTPS health and the certificate subject.

   ```bash
   curl -fsS https://oobir.westcountytech.com/api/health
   echo | openssl s_client -servername oobir.westcountytech.com \
     -connect oobir.westcountytech.com:443 2>/dev/null \
     | openssl x509 -noout -subject -issuer -dates
   ```

6. After the new TTL has propagated and the checks are stable, raise the TTL
   back to its normal value. A later AWS deploy now treats public HTTPS
   failure as a reason to roll back, because DNS already points at AWS.

## 11. Rollback

Rollback is a DNS move plus scaling the Azure writers back up. Do not destroy
the AWS stack and do not delete either database.

1. In GoDaddy, point the `oobir` A record back to the old Azure IP
   `130.131.120.88`. Use a low TTL, then verify with
   `dig +short oobir.westcountytech.com`.
2. Stop the AWS writers so the AWS copy stops changing, then scale the Azure
   writers back to the counts recorded in section 8. Postgres stayed up, so its
   data is intact. Run the first block on the Lightsail host and the second on
   the Azure VM.

   ```bash
   cd /opt/oobir
   docker compose --env-file .env --env-file image.env stop app daily-sync
   ```

   ```bash
   # Use the replica counts recorded in section 8; normally 1.
   k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n oobir \
     scale deployment/oobir-app deployment/oobir-daily-sync --replicas=1
   k3s kubectl --kubeconfig /etc/rancher/k3s/k3s.yaml -n oobir \
     rollout status deployment/oobir-app
   ```

3. Check `https://oobir.westcountytech.com/api/health` after the DNS TTL
   expires and the Azure ingress is serving again.
4. Record any writes made on AWS after the cutover. They are not on Azure.
   If they matter, dump the AWS database and restore it to Azure before
   declaring rollback complete; otherwise document the gap and the time range.
   Keep daily-sync running on only one host.
5. Keep the AWS instance, its Postgres volume, and the Terraform state in place
   until Greg decides what to do with them. The Azure PVC stays as well.

## 12. After cutover checklist

- [ ] DNS resolves to the Lightsail static IP from both GoDaddy nameservers.
- [ ] `https://oobir.westcountytech.com/api/health` returns healthy.
- [ ] Row counts on AWS match the Azure snapshot.
- [ ] Set repository variable `DEPLOY_TARGET=aws` only if automatic deploys are
      wanted; leave it unset for manual-only deploys, and unset it if you
      rolled back.
- [ ] Watch the first few nightly dumps in `/opt/oobir/backups` and
      `/var/log/oobir-pg-dump.log`. The cron runs at 03:30 UTC and keeps 14
      days.
- [ ] Run one more manual Deploy with `target: aws` and `dry_run: false` to
      confirm the normal path after DNS.
- [ ] Leave Azure running, with app and daily-sync at zero, until Greg decides
      to retire it. Do not delete the Azure data or PVC before a trusted dump
      exists.
- [ ] If an IAM user was used for Terraform, disable or rotate its access key
      when the Terraform work is finished, or keep using Identity Center.
