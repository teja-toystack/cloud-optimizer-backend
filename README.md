# Cloud Optimizer backend

Django + DRF API, Celery workers, and AWS provider plug-in.

Work happens on the `dev` branch.

## Runtime configuration

The process **will not start** if a required environment variable is missing. There are no in-code defaults.

Copy `.env.example` to `.env` and fill every key. Docker / ECS / systemd must inject the same variables at runtime.

## Database migrations

Migrations are **Python only**. Do not write SQL by hand.

1. Developers change models, then run:

   ```bash
   python manage.py makemigrations
   ```

   Commit the new files under `apps/*/migrations/`.

2. Apply them against the target database (local, staging, or prod):

   ```bash
   python manage.py migrate
   ```

   or, with Docker:

   ```bash
   docker run --env-file .env <image> migrate
   ```

`migrate` is **not** run automatically on container start. Run it as a one-off before or during deploy.

First-time setup:

```bash
python manage.py migrate
python manage.py bootstrap_admin \
  --email you@company.com \
  --password '<strong-password>' \
  --name 'Your Name' \
  --org-name 'Toystack' \
  --currency INR
```

## Docker

```bash
docker build -t cloud-optimizer-backend .
docker run --env-file .env -p $PORT:$PORT cloud-optimizer-backend web
docker run --env-file .env cloud-optimizer-backend worker
docker run --env-file .env cloud-optimizer-backend beat
docker run --env-file .env cloud-optimizer-backend migrate
```

## What you configure where

| Item | Where |
|---|---|
| Postgres, Redis, JWT, cookies, Fernet key, Bedrock model, platform AWS credentials | Backend `.env` only |
| Customer AWS accounts (role ARN, display name, regions) | Frontend → Cloud Providers wizard |
| Users, roles, org currency / thresholds | Frontend → Settings |
| Scan run / Analyze | Frontend → Optimization / Cost Optimization |

The UI never receives platform AWS keys, `FERNET_KEY`, `DATABASE_URL`, or `REDIS_URL`.

## Platform AWS account (this application's own account)

The backend assumes customer roles and calls Bedrock **from this account**.

Create an IAM user **or** (better) a task/instance role used by the container.

Minimum permissions:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "sts:AssumeRole",
      "Resource": "arn:aws:iam::*:role/CloudOptimizerReadOnly*"
    },
    {
      "Effect": "Allow",
      "Action": ["bedrock:InvokeModel", "bedrock:Converse"],
      "Resource": "*"
    },
    {
      "Effect": "Allow",
      "Action": ["pricing:GetProducts", "ec2:DescribeInstanceTypes"],
      "Resource": "*"
    }
  ]
}
```

Then set:

- `PLATFORM_AWS_ACCOUNT_ID` — 12-digit account id of this platform account
- `AWS_REGION` / `BEDROCK_REGION` — e.g. `ap-south-1`
- `BEDROCK_MODEL_ID` — a model you enabled in the Bedrock console (Claude Sonnet-class is recommended)
- `AWS_USE_INSTANCE_CREDENTIALS=true` if the container already has an instance/task role
- otherwise `AWS_USE_INSTANCE_CREDENTIALS=false` plus `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`

Also enable model access in **Bedrock → Model access** for that region (or use a cross-region inference profile id).

## Customer AWS account (connected from the UI)

No access keys are stored. The customer (or you, on a sandbox account) creates a **read-only IAM role** via CloudFormation.

1. In the UI: Cloud Providers → Add → AWS → enter a display name.
2. The API generates a unique `ExternalId` and a CloudFormation quick-create link.
3. Create the stack. Copy the `RoleArn` output.
4. Paste it and click **Test connection**.
5. Run an optimization scan.

The template is also served at `GET /api/public/aws/readonly-role.yaml`.

Trust policy is locked to `PLATFORM_AWS_ACCOUNT_ID` + the generated ExternalId (confused-deputy protection).

## First slice implemented

- Login, orgs, roles, JWT (access in response, refresh in HttpOnly cookie)
- Cloud account add / test / remove
- Celery full scan: EC2 discovery, CloudWatch CPU, activity classification
- Cost Explorer daily sync
- `aws.ec2.rightsize` rule
- Bedrock explanations (numbers still come from Python)
