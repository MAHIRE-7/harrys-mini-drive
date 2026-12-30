# Harry's Mini Drive

A small, beginner-friendly file-sharing web app built for a YouTube tutorial on **AWS 3-tier architecture** (no login or user accounts).

- **Display name:** Harry's Mini Drive
- **AWS resource & service prefix:** `harrys-mini-drive`
- **Database name:** `harrys_mini_drive`
- **Default region:** `ap-south-1` (Mumbai, configurable via `AWS_REGION`)
- **OS:** Amazon Linux 2023 (AL2023)

---

## Features

1. **Upload a file** (max **10 MB**) with a live progress bar.
2. **List files** with name, size, and upload date (newest first).
3. **Download a file** via a short-lived SigV4 presigned URL (saves with the original file name).
4. **Create a share link** valid for **10 minutes**, with a **Copy** button that works over plain HTTP.
5. **Delete a file** with a confirmation modal (removes from both S3 and MySQL).

Additional highlights:
- Clean, high-contrast, mobile-friendly UI suitable for screen recordings.
- Clear success/error alerts and an empty state.
- Safe DOM rendering (never uses `innerHTML` for file names or server data).
- 10 MB upload limit enforced in the **browser**, **Nginx**, and **Flask**.
- No hardcoded AWS access keys — uses the EC2 IAM role only.

---

## Architecture Diagram

```mermaid
flowchart TB
    User["Browser (Your IP only)"]
    ALB["Application Load Balancer<br/>(Public Subnets: AZ-a & AZ-b, HTTP :80)"]
    FE["Frontend EC2 - Nginx<br/>(Private Subnet AZ-a, :80)"]
    BE["Backend EC2 - Flask / Gunicorn<br/>(Private Subnet AZ-a, :3000)"]
    RDS["RDS MySQL (Single-AZ)<br/>(Private DB Subnet AZ-a, :3306)"]
    S3["Amazon S3 Bucket (Private)<br/>via S3 Gateway Endpoint"]

    User -->|"HTTP :80"| ALB
    ALB -->|"HTTP :80"| FE
    FE -->|"/api/* & /health<br/>HTTP :3000"| BE
    BE -->|"MySQL :3306"| RDS
    BE -->|"HTTPS (Gateway Endpoint)<br/>IAM Role"| S3
    User -.->|"Direct Presigned GET URL<br/>(Download / 10-min Share)"| S3
```

### Quick ASCII Overview

```text
  Browser (My IP)
       │ HTTP :80
       ▼
  ALB (public-a, public-b)
       │ HTTP :80 (SG: ALB -> Frontend)
       ▼
  Frontend EC2 / Nginx (private-frontend-a)
       │ /api & /health, HTTP :3000 (SG: Frontend -> Backend)
       ▼
  Backend EC2 / Flask + Gunicorn (private-backend-a)
       ├──► RDS MySQL (private-db-a, :3306)     [SG: Backend -> RDS]
       └──► S3 Private Bucket (via S3 Gateway Endpoint + IAM Role)
```

---

## Project Structure

```text
harrys-mini-drive/
├── frontend/
│   ├── index.html                           # Page layout & share/delete modals
│   ├── styles.css                           # Responsive, screen-recording-friendly styles
│   ├── app.js                               # XHR progress bar, safe DOM rendering, HTTP copy fallback
│   ├── Dockerfile                           # Nginx container (auto-templates BACKEND_HOST/PORT)
│   ├── nginx.conf.template                  # Nginx proxy template substituted at container startup
│   ├── docker-compose.yml                   # Standalone Compose file for Frontend EC2
│   └── .env.example                         # BACKEND_HOST, BACKEND_PORT, FRONTEND_PORT
├── backend/
│   ├── app.py                               # Flask API (6 routes, PyMySQL, boto3 SigV4)
│   ├── Dockerfile                           # Python/Gunicorn container
│   ├── docker-compose.yml                   # Standalone Compose file for Backend EC2
│   └── .env.example                         # DB_*, S3_BUCKET, AWS_REGION, BACKEND_PORT
├── config/
│   ├── nginx/
│   │   └── harrys-mini-drive.conf           # Serves UI & proxies /api and /health to backend
│   ├── systemd/
│   │   └── harrys-mini-drive.service        # Runs Gunicorn on port 3000 with EnvironmentFile
│   └── iam/
│       └── harrys-mini-drive-s3-policy.json # Least-privilege S3 policy (Put/Get/DeleteObject)
├── tests/
│   └── test_app.py                          # Local unit tests (mocked S3 & MySQL)
├── docker-compose.yml                       # Runs frontend (Nginx) and backend (Flask/Gunicorn)
├── .dockerignore                            # Keeps secrets, venvs, and tests out of images
├── schema.sql                               # Creates harrys_mini_drive DB and files table
├── requirements.txt                         # Flask, gunicorn, boto3, PyMySQL
├── .env.example                             # Template for backend environment variables
├── .gitignore                               # Ignores .env, venv, __pycache__, etc.
└── README.md
```

---

## API Endpoints

| Method | Path | Purpose | Success Status |
|---|---|---|---|
| `GET` | `/health` | App and MySQL connectivity check | `200` (`503` if DB down) |
| `GET` | `/api/files` | List files (newest first) | `200` |
| `POST` | `/api/files` | Upload multipart `file` (max 10 MB) | `201` |
| `GET` | `/api/files/<id>/download` | Return presigned download URL (`attachment`) | `200` |
| `POST` | `/api/files/<id>/share` | Return 10-minute presigned share URL | `200` |
| `DELETE` | `/api/files/<id>` | Delete file from S3 and MySQL | `200` |

All endpoints return JSON, including error responses (`400`, `404`, `405`, `413`, `500`, `503`).

---

## Local Testing (with Mocks)

No AWS account is needed to run the automated backend tests locally.

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
python -m unittest discover -s tests -v
```

To preview the API locally against a local MySQL database, copy `.env.example` to `.env`, set the variables in your shell, and run `python backend/app.py`.

---

## Docker Compose

### Option A: Separate EC2 Instances (Each Module Has Its Own `.env` & Compose File)

**Backend EC2** (set Instance Metadata Options → **Metadata response hop limit = `2`** so `boto3` inside the container can reach the EC2 IAM role):
```bash
cd /opt/harrys-mini-drive/backend
cp .env.example .env
nano .env   # fill in DB_HOST, DB_USER, DB_PASSWORD, DB_NAME, S3_BUCKET, AWS_REGION
docker compose up -d --build
```

**Frontend EC2:**
```bash
cd /opt/harrys-mini-drive/frontend
cp .env.example .env
nano .env   # set BACKEND_HOST to your Backend EC2 private IPv4
docker compose up -d --build
```

`frontend/nginx.conf.template` automatically plugs in `BACKEND_HOST` and `BACKEND_PORT` when the container starts (no `sed` needed).

### Option B: Both Together Locally (Root Compose File)

```bash
cp .env.example .env
# Edit .env with your DB_HOST, DB_USER, DB_PASSWORD, DB_NAME, S3_BUCKET, and AWS_REGION

docker compose up --build
```

- **Frontend (Nginx):** `http://localhost:8080` (uses default `BACKEND_HOST=backend`)
- **Backend (Flask/Gunicorn):** `http://localhost:3000` (also proxied at `http://localhost:8080/api/` and `http://localhost:8080/health`)
- Stop containers with `docker compose down`.

> Note: `config/nginx/harrys-mini-drive.conf` remains unchanged for the non-Docker EC2 Nginx setup. Do **not** bake AWS access keys into Docker images.

---

## Reference Plan (Copy This While Recording)

### Subnet Plan (`10.0.0.0/16` in `ap-south-1`)

| Name | CIDR | AZ | Purpose |
|---|---|---|---|
| `harrys-mini-drive-public-a` | `10.0.1.0/24` | `ap-south-1a` | ALB + NAT Gateway |
| `harrys-mini-drive-public-b` | `10.0.2.0/24` | `ap-south-1b` | ALB (2nd AZ required) |
| `harrys-mini-drive-private-frontend-a` | `10.0.11.0/24` | `ap-south-1a` | Frontend EC2 (Nginx) |
| `harrys-mini-drive-private-backend-a` | `10.0.12.0/24` | `ap-south-1a` | Backend EC2 (Flask) |
| `harrys-mini-drive-private-db-a` | `10.0.21.0/24` | `ap-south-1a` | RDS MySQL (primary AZ) |
| `harrys-mini-drive-private-db-b` | `10.0.22.0/24` | `ap-south-1b` | Empty subnet for DB subnet group (2nd AZ required) |

### Security Group Plan

| Security Group | Inbound Rule | Source | Notes |
|---|---|---|---|
| `harrys-mini-drive-alb-sg` | HTTP `80` | **My IP** | Public entry point |
| `harrys-mini-drive-frontend-sg` | HTTP `80` | `harrys-mini-drive-alb-sg` | No SSH |
| `harrys-mini-drive-backend-sg` | Custom TCP `3000` | `harrys-mini-drive-frontend-sg` | No SSH |
| `harrys-mini-drive-rds-sg` | MySQL/Aurora `3306` | `harrys-mini-drive-backend-sg` | Private only |

Leave default **Outbound** rules as **All traffic → `0.0.0.0/0`** on EC2 security groups so SSM, `dnf`, and `pip` work through the NAT Gateway.

---

## Step-by-Step AWS Console Guide

Switch the AWS Console region (top-right) to **Asia Pacific (Mumbai) `ap-south-1`**.

### 1. Create the VPC
1. Go to **VPC → Your VPCs → Create VPC**.
2. Choose **VPC only**.
3. Name tag: `harrys-mini-drive-vpc`
4. IPv4 CIDR block: `10.0.0.0/16`
5. Click **Create VPC**.
6. Open the VPC → **Actions → Edit VPC settings** → enable **DNS hostnames** → **Save**.

### 2. Create Two Public Subnets (Different AZs for ALB)
Go to **VPC → Subnets → Create subnet**, select `harrys-mini-drive-vpc`, and create:
1. `harrys-mini-drive-public-a` — AZ: `ap-south-1a` — CIDR: `10.0.1.0/24`
2. `harrys-mini-drive-public-b` — AZ: `ap-south-1b` — CIDR: `10.0.2.0/24`

### 3. Create Private Subnets
In the same VPC, create four private subnets (EC2 & RDS all live in `ap-south-1a`; `private-db-b` satisfies the RDS two-AZ subnet group requirement):
1. `harrys-mini-drive-private-frontend-a` — AZ: `ap-south-1a` — CIDR: `10.0.11.0/24`
2. `harrys-mini-drive-private-backend-a` — AZ: `ap-south-1a` — CIDR: `10.0.12.0/24`
3. `harrys-mini-drive-private-db-a` — AZ: `ap-south-1a` — CIDR: `10.0.21.0/24`
4. `harrys-mini-drive-private-db-b` — AZ: `ap-south-1b` — CIDR: `10.0.22.0/24`

### 4. Create & Attach an Internet Gateway
1. Go to **VPC → Internet gateways → Create internet gateway**.
2. Name: `harrys-mini-drive-igw` → **Create internet gateway**.
3. Click **Actions → Attach to VPC** → choose `harrys-mini-drive-vpc` → **Attach internet gateway**.

### 5. Create a NAT Gateway
> **Cost note:** NAT Gateway is billed per hour and per GB. Remember to delete it in the cleanup step when you finish recording.

1. Go to **VPC → NAT gateways → Create NAT gateway**.
2. Name: `harrys-mini-drive-nat`
3. Subnet: `harrys-mini-drive-public-a`
4. Connectivity type: **Public**
5. Click **Allocate Elastic IP**, then **Create NAT gateway**.
6. Wait until status changes to **Available**.

### 6. Create & Configure Route Tables
Go to **VPC → Route tables** and create three route tables in `harrys-mini-drive-vpc`:

1. **`harrys-mini-drive-public-rt`**
   - **Routes → Edit routes → Add route:** `0.0.0.0/0` → Target: **Internet Gateway** (`harrys-mini-drive-igw`) → **Save changes**.
   - **Subnet associations → Edit subnet associations:** select `harrys-mini-drive-public-a` and `harrys-mini-drive-public-b` → **Save**.

2. **`harrys-mini-drive-private-app-rt`**
   - **Routes → Edit routes → Add route:** `0.0.0.0/0` → Target: **NAT Gateway** (`harrys-mini-drive-nat`) → **Save changes**.
   - **Subnet associations:** select `harrys-mini-drive-private-frontend-a` and `harrys-mini-drive-private-backend-a` → **Save**.

3. **`harrys-mini-drive-private-db-rt`**
   - Keep only the default `local` route (`10.0.0.0/16` → `local`).
   - **Subnet associations:** select `harrys-mini-drive-private-db-a` and `harrys-mini-drive-private-db-b` → **Save**.

### 7. Create an S3 Gateway Endpoint
This lets your backend talk to S3 directly over AWS's private network instead of paying NAT Gateway data charges for file uploads/deletes.

1. Go to **VPC → Endpoints → Create endpoint**.
2. Name: `harrys-mini-drive-s3-endpoint`
3. Service category: **AWS services**
4. Search for `com.amazonaws.ap-south-1.s3` and select the row with Type **Gateway**.
5. VPC: `harrys-mini-drive-vpc`
6. Route tables: check **`harrys-mini-drive-private-app-rt`**.
7. Policy: **Full access** (your IAM role policy enforces least-privilege permissions).
8. Click **Create endpoint**.

### 8. Create Security Groups
Go to **VPC → Security groups → Create security group** (always select `harrys-mini-drive-vpc`). Create them in this order:

1. **`harrys-mini-drive-alb-sg`**
   - Inbound: Type `HTTP`, Port `80`, Source **`My IP`**
2. **`harrys-mini-drive-frontend-sg`**
   - Inbound: Type `HTTP`, Port `80`, Source **`harrys-mini-drive-alb-sg`**
3. **`harrys-mini-drive-backend-sg`**
   - Inbound: Type `Custom TCP`, Port `3000`, Source **`harrys-mini-drive-frontend-sg`**
4. **`harrys-mini-drive-rds-sg`**
   - Inbound: Type `MySQL/Aurora`, Port `3306`, Source **`harrys-mini-drive-backend-sg`**

Do **not** add any SSH (`22`) rule — we connect with **SSM Session Manager**.

### 9. Create the Private S3 Bucket
1. Go to **S3 → Create bucket**.
2. AWS Region: **`ap-south-1`**
3. Bucket name: `harrys-mini-drive-files-<your-unique-suffix>` (must be globally unique, lowercase, no spaces).
4. **Block Public Access settings:** keep **Block *all* public access** checked (ON).
5. Default encryption: **SSE-S3** (default).
6. Click **Create bucket** and note the exact bucket name.

### 10. Create IAM Roles (S3 Access + SSM Session Manager)

#### A. Backend EC2 Role (`harrys-mini-drive-backend-role`)
1. Go to **IAM → Policies → Create policy → JSON**.
2. Paste the contents of [`config/iam/harrys-mini-drive-s3-policy.json`](config/iam/harrys-mini-drive-s3-policy.json), replacing `YOUR_BUCKET_NAME` with your actual bucket name.
3. Click **Next**, name it `harrys-mini-drive-s3-policy`, and click **Create policy**.
4. Go to **IAM → Roles → Create role**.
5. Trusted entity: **AWS service** → Use case: **EC2** → **Next**.
6. Attach **two** policies:
   - `harrys-mini-drive-s3-policy` (your custom policy: `PutObject`, `GetObject`, `DeleteObject` only)
   - `AmazonSSMManagedInstanceCore` (for SSM Session Manager login without SSH)
7. Name: `harrys-mini-drive-backend-role` → **Create role**.

#### B. Frontend EC2 Role (`harrys-mini-drive-frontend-ssm-role`)
The frontend EC2 does **not** touch S3, so it only needs SSM access:
1. **IAM → Roles → Create role → AWS service → EC2 → Next**.
2. Attach **`AmazonSSMManagedInstanceCore`** only.
3. Name: `harrys-mini-drive-frontend-ssm-role` → **Create role**.

### 11. Create the DB Subnet Group (Covering Two AZs)
1. Go to **RDS → Subnet groups → Create DB subnet group**.
2. Name: `harrys-mini-drive-db-subnet-group`
3. Description: `Private DB subnets for Harry's Mini Drive`
4. VPC: `harrys-mini-drive-vpc`
5. Availability Zones: select **`ap-south-1a`** and **`ap-south-1b`**.
6. Subnets: select **`harrys-mini-drive-private-db-a`** and **`harrys-mini-drive-private-db-b`**.
7. Click **Create**.

### 12. Create RDS MySQL (Single-AZ)
1. Go to **RDS → Databases → Create database**.
2. Creation method: **Standard create**
3. Engine: **MySQL** (MySQL 8.0)
4. Templates: **Free tier** (Single-AZ)
5. DB instance identifier: `harrys-mini-drive-db`
6. Master username: `admin`
7. Master password: set a strong password (no quotes/backslashes makes shell setup simpler) and save it securely.
8. Instance class: `db.t3.micro` or `db.t4g.micro` (Free tier default).
9. Storage: 20 GiB `gp3` (disable storage autoscaling to keep tutorial costs predictable).
10. Connectivity:
    - VPC: `harrys-mini-drive-vpc`
    - DB subnet group: `harrys-mini-drive-db-subnet-group`
    - Public access: **No**
    - Existing VPC security group: **`harrys-mini-drive-rds-sg`** (remove `default`)
    - Availability Zone: **`ap-south-1a`** (same AZ as EC2)
11. Open **Additional configuration**:
    - Initial database name: **`harrys_mini_drive`**
12. Click **Create database** and wait until status is **Available**. Copy the **Endpoint** address.

### 13. Launch & Configure the Backend EC2
1. Go to **EC2 → Launch instance**.
2. Name: `harrys-mini-drive-backend`
3. AMI: **Amazon Linux 2023 AMI**
4. Instance type: `t2.micro` or `t3.micro`
5. Key pair: **Proceed without a key pair** (no SSH)
6. Network settings → **Edit**:
   - VPC: `harrys-mini-drive-vpc`
   - Subnet: **`harrys-mini-drive-private-backend-a`**
   - Auto-assign public IP: **Disable**
   - Security group: **`harrys-mini-drive-backend-sg`**
7. **Advanced details → IAM instance profile:** select **`harrys-mini-drive-backend-role`**.
8. Click **Launch instance**. Note its **Private IPv4 address** (`BACKEND_PRIVATE_IP`).
9. Wait ~2 minutes, then select the instance → **Connect → Session Manager → Connect**.

Run these commands inside the Backend SSM terminal:

```bash
# 1. Install Python, pip, git, and MySQL CLI (mariadb105 provides "mysql" on AL2023)
sudo dnf update -y
sudo dnf install -y python3 python3-pip git mariadb105

# 2. Copy or clone the project into /opt/harrys-mini-drive
sudo mkdir -p /opt/harrys-mini-drive
sudo chown ec2-user:ec2-user /opt/harrys-mini-drive
# If your repo is on GitHub:
#   git clone https://github.com/YOUR_USER/harrys-mini-drive.git /opt/harrys-mini-drive
# Or paste the files: backend/app.py, schema.sql, requirements.txt, config/systemd/harrys-mini-drive.service

# 3. Create virtual environment and install dependencies
cd /opt/harrys-mini-drive
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
deactivate

# 4. Initialize the database table in RDS
mysql -h YOUR_RDS_ENDPOINT -u admin -p harrys_mini_drive < /opt/harrys-mini-drive/schema.sql

# 5. Create environment file (no AWS access keys!)
sudo cp /opt/harrys-mini-drive/.env.example /etc/harrys-mini-drive.env
sudo chmod 600 /etc/harrys-mini-drive.env
sudo nano /etc/harrys-mini-drive.env
# Fill in DB_HOST, DB_USER, DB_PASSWORD, DB_NAME=harrys_mini_drive, S3_BUCKET, AWS_REGION=ap-south-1

# 6. Install and start the systemd service
sudo cp /opt/harrys-mini-drive/config/systemd/harrys-mini-drive.service /etc/systemd/system/harrys-mini-drive.service
sudo systemctl daemon-reload
sudo systemctl enable --now harrys-mini-drive
sudo systemctl status harrys-mini-drive

# 7. Test locally on the backend instance
curl http://127.0.0.1:3000/health
```

Expected response:
```json
{"database":"connected","status":"ok"}
```

### 14. Launch & Configure the Frontend EC2
1. Go to **EC2 → Launch instance**.
2. Name: `harrys-mini-drive-frontend`
3. AMI: **Amazon Linux 2023 AMI**
4. Instance type: `t2.micro` or `t3.micro`
5. Key pair: **Proceed without a key pair**
6. Network settings → **Edit**:
   - VPC: `harrys-mini-drive-vpc`
   - Subnet: **`harrys-mini-drive-private-frontend-a`**
   - Auto-assign public IP: **Disable**
   - Security group: **`harrys-mini-drive-frontend-sg`**
7. **Advanced details → IAM instance profile:** select **`harrys-mini-drive-frontend-ssm-role`**.
8. Click **Launch instance**.
9. Wait ~2 minutes, then **Connect → Session Manager → Connect**.

Run these commands inside the Frontend SSM terminal:

```bash
# 1. Install Nginx and git
sudo dnf update -y
sudo dnf install -y nginx git

# 2. Get the project files (or create /usr/share/nginx/html/harrys-mini-drive manually)
sudo mkdir -p /opt/harrys-mini-drive
sudo chown ec2-user:ec2-user /opt/harrys-mini-drive
# If your repo is on GitHub:
#   git clone https://github.com/YOUR_USER/harrys-mini-drive.git /opt/harrys-mini-drive

# 3. Copy static frontend files to Nginx web root
sudo mkdir -p /usr/share/nginx/html/harrys-mini-drive
sudo cp /opt/harrys-mini-drive/frontend/* /usr/share/nginx/html/harrys-mini-drive/
sudo chmod 644 /usr/share/nginx/html/harrys-mini-drive/*

# 4. Copy Nginx site config and set your Backend private IP
sudo cp /opt/harrys-mini-drive/config/nginx/harrys-mini-drive.conf /etc/nginx/conf.d/harrys-mini-drive.conf
sudo sed -i 's/BACKEND_PRIVATE_IP/YOUR_BACKEND_PRIVATE_IP/g' /etc/nginx/conf.d/harrys-mini-drive.conf

# 5. Important on AL2023: open /etc/nginx/nginx.conf and comment out the default
#    "server { listen 80; ... }" block so it doesn't conflict with default_server.
sudo nano /etc/nginx/nginx.conf

# 6. Validate config and start Nginx
sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl status nginx

# 7. Verify proxy from frontend to backend
curl http://127.0.0.1/health
```

### 15. Create the Target Group & Application Load Balancer (ALB)

#### A. Target Group
1. Go to **EC2 → Target Groups → Create target group**.
2. Target type: **Instances**
3. Name: `harrys-mini-drive-tg`
4. Protocol / Port: **HTTP** / **80**
5. VPC: `harrys-mini-drive-vpc`
6. Health check path: **`/health`**
7. Click **Next**, select **`harrys-mini-drive-frontend`**, click **Include as pending below**, then **Create target group**.

#### B. Application Load Balancer
1. Go to **EC2 → Load Balancers → Create load balancer → Application Load Balancer**.
2. Name: `harrys-mini-drive-alb`
3. Scheme: **Internet-facing**
4. IP address type: **IPv4**
5. Network mapping:
   - VPC: `harrys-mini-drive-vpc`
   - Mappings: select **`ap-south-1a` (`harrys-mini-drive-public-a`)** and **`ap-south-1b` (`harrys-mini-drive-public-b`)**.
6. Security group: **`harrys-mini-drive-alb-sg`** (remove `default`).
7. Listeners and routing: **HTTP : 80** → Forward to **`harrys-mini-drive-tg`**.
8. Click **Create load balancer**.
9. Wait until the ALB is **Active** and the target group shows **`healthy`**.

### 16. Testing Checklist
Open `http://<YOUR_ALB_DNS_NAME>` in your browser (from the IP allowed in `harrys-mini-drive-alb-sg`):

1. **Empty state:** confirm "No files uploaded yet" appears cleanly.
2. **Upload:** upload a small PDF/image and watch the progress bar reach 100%.
3. **Duplicate name:** upload another file with the exact same name; verify both appear (unique S3 keys).
4. **Size limit:** try uploading a file > 10 MB; verify the browser shows a clear error (and confirm Nginx/Flask reject it too if tested via `curl`).
5. **Download:** click **Download**; verify the file downloads with its original name.
6. **Share link:** click **Share → Copy** over plain `http://...`; paste the link in an incognito tab and verify it downloads. (It expires automatically after 10 minutes.)
7. **Delete:** click **Delete → Cancel** (file stays), then **Delete → Delete File** (file disappears from UI, S3 bucket, and MySQL table).
8. **Mobile layout:** shrink the browser window or open DevTools mobile view and verify rows stack cleanly.

Quick API check with `curl`:
```bash
curl http://YOUR_ALB_DNS_NAME/health
curl http://YOUR_ALB_DNS_NAME/api/files
```

---

### 17. Troubleshooting

| Symptom | Likely Cause | Fix |
|---|---|---|
| **Browser times out opening ALB** | Your public IP changed, or ALB SG doesn't allow port 80 from your IP | Update `harrys-mini-drive-alb-sg` inbound HTTP 80 rule to **My IP**. |
| **Target group stays `Unhealthy`** | Nginx not running, default server block conflict, or `/health` failing | Check `sudo nginx -t`, `sudo systemctl status nginx`, and `curl http://127.0.0.1/health` on Frontend EC2. |
| **502 Bad Gateway** | Wrong `BACKEND_PRIVATE_IP`, Gunicorn stopped, or `harrys-mini-drive-backend-sg` blocking port 3000 | Check `sudo systemctl status harrys-mini-drive`, `sudo journalctl -u harrys-mini-drive -n 50`, and confirm Backend SG allows TCP `3000` from `harrys-mini-drive-frontend-sg`. |
| **503 on `/health`** | RDS security group, wrong DB credentials, or `schema.sql` not run | Confirm `harrys-mini-drive-rds-sg` allows `3306` from `harrys-mini-drive-backend-sg` and double-check `/etc/harrys-mini-drive.env`. |
| **`AccessDenied` on upload/delete** | IAM policy bucket name typo or role not attached | Check `harrys-mini-drive-s3-policy` resource matches `arn:aws:s3:::YOUR_BUCKET_NAME/*` and verify `harrys-mini-drive-backend-role` is attached to Backend EC2. |
| **Presigned link fails with signature/redirect error** | Wrong `AWS_REGION` in `/etc/harrys-mini-drive.env` | Ensure `AWS_REGION` matches the exact S3 bucket region (`ap-south-1`), then `sudo systemctl restart harrys-mini-drive`. |
| **413 Request Entity Too Large** | File > 10 MB, or Nginx `client_max_body_size` wasn't applied | Verify `client_max_body_size 11m;` is loaded and run `sudo systemctl reload nginx`. |
| **SSM Session Manager button is disabled** | EC2 lacks `AmazonSSMManagedInstanceCore`, or private route table lacks NAT Gateway | Confirm the role is attached, `harrys-mini-drive-private-app-rt` routes `0.0.0.0/0` to the NAT Gateway, and wait 1–2 minutes. |

---

### 18. Cleanup (Exact Order to Stop All Charges)

Delete resources in this order so dependencies don't block deletion:

1. **Application Load Balancer:** delete `harrys-mini-drive-alb`.
2. **Target Group:** delete `harrys-mini-drive-tg`.
3. **EC2 Instances:** terminate `harrys-mini-drive-frontend` and `harrys-mini-drive-backend`.
4. **RDS Database:** delete `harrys-mini-drive-db` (uncheck "Create final snapshot" and "Retain automated backups" if you don't need them).
5. **DB Subnet Group:** delete `harrys-mini-drive-db-subnet-group` (after RDS finishes deleting).
6. **S3 Bucket:** **Empty** `harrys-mini-drive-files-<suffix>` first, then **Delete** the bucket.
7. **S3 Gateway Endpoint:** delete `harrys-mini-drive-s3-endpoint`.
8. **NAT Gateway:** delete `harrys-mini-drive-nat` (wait until status is **Deleted**).
9. **Elastic IP:** release the Elastic IP allocated for the NAT Gateway (important — unattached EIPs are billed!).
10. **IAM Roles & Policy:** delete `harrys-mini-drive-backend-role`, `harrys-mini-drive-frontend-ssm-role`, and `harrys-mini-drive-s3-policy`.
11. **VPC:** delete `harrys-mini-drive-vpc` (or delete security groups, route tables, subnets, and detach/delete the Internet Gateway first, then delete the VPC).
