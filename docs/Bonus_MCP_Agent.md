# ExamVault Bonus 1 — AI Agent / MCP Server & Automatic HTTPS

This bonus extends ExamVault with a dedicated, least-privilege **Model Context Protocol (MCP)** container (`mcp-service`) exposed behind an automatic **Caddy HTTPS** reverse proxy, implementing the optional AI/MCP bonus path proposed in Milestone A.

---

## 1. Architecture & Network Isolation

```mermaid
flowchart LR
    Client["AI Client<br/>(Gemini CLI / MCP Inspector / App Agent)"]
    Caddy["caddy (caddy:2.11.9-alpine)<br/>Ports 80 & 443 (Auto Let's Encrypt TLS)"]
    Nginx["frontend (nginx:1.27-alpine)<br/>Internal :80 | /mcp -> mcp-service<br/>Blocks /internal/* (403)"]
    MCP["mcp-service (python:3.12-slim)<br/>Internal :8004 | Non-root appuser<br/>frontend-net ONLY | Bearer Auth + Rate Limit"]
    Cat["catalog-service (:8002)<br/>frontend-net + backend-net"]
    Sub["submission-review-service (:8001)<br/>frontend-net + backend-net"]
    PG[("postgres (:5432)<br/>backend-net ONLY")]
    Doc["document-service (:8003)<br/>backend-net ONLY"]

    Client -->|"HTTPS :443 /mcp<br/>Authorization: Bearer <token>"| Caddy
    Caddy -->|"HTTP :80 (frontend-net)"| Nginx
    Nginx -->|"/mcp & /agent/*"| MCP
    MCP -->|"GET /api/catalog/exams"| Cat
    MCP -->|"X-Internal-Token<br/>/internal/submissions/*/status<br/>/internal/review-requests"| Sub
    Cat --> PG
    Sub --> PG
    Cat --> Doc
    Sub --> Doc
```

**Key Containment Property:** `mcp-service` attaches **only** to `frontend-net`. It cannot DNS-resolve or connect to `postgres` (`5432`) or `document-service` (`8003`), and `frontend` does not depend on `mcp-service` at startup so ExamVault remains available even if `mcp-service` is stopped.

---

## 2. Exposed MCP Tools (Streamable HTTP at `/mcp`)

All tools run over stateless Streamable HTTP (`json_response=True`) via `mcp==1.30.0` (`FastMCP`).

### 2.1 `search_exams` *(read-only)*
- **Annotations:** `readOnlyHint=True`, `openWorldHint=False`
- **Parameters:**
  - `course_code` (`string | null`, max 32 chars, e.g. `"CSE363"`)
  - `semester` (`string | null`, max 32 chars, e.g. `"Fall 2026"`)
  - `exam_type` (`string | null`, max 64 chars, e.g. `"Midterm"`, `"Quiz 2"`)
  - `query` (`string | null`, max 100 chars)
  - `limit` (`integer`, default `20`, range `1..50`)
- **Returns:** `{ "total": int, "items": [ { submission_id, course_code, semester, exam_type, display_title, current_version, reviewer_note, published_at, download_url, versions_url } ] }`
- **Scope:** Queries `catalog-service` only; `Pending` and `Rejected` submissions are never exposed.

### 2.2 `check_solution_status` *(read-only)*
- **Annotations:** `readOnlyHint=True`, `openWorldHint=False`
- **Parameters:**
  - `submission_id` (`integer >= 1`)
- **Returns:** Submission metadata (`id`, `course_code`, `semester`, `exam_type`, `display_title`, `status`, `reviewer_note`, `current_version`, `created_at`, `updated_at`), `is_published` boolean, human-readable `summary`, and the 20 most recent `review_requests`.
- **Note:** Deliberately omits `object_key` so internal storage paths are never disclosed.

### 2.3 `request_solution_review` *(non-destructive write)*
- **Annotations:** `readOnlyHint=False`, `destructiveHint=False`, `idempotentHint=False`, `openWorldHint=False`
- **Parameters:**
  - `submission_id` (`integer >= 1`)
  - `message` (`string`, `10..1000` chars)
- **Behavior:** Files an `Open` row in PostgreSQL `review_db.review_requests` attributed automatically to the authenticated Bearer token's client name (`requested_by`). Appears in the **AI agent review requests** panel inside the Reviewer Queue UI for human verification. **Never modifies, approves, or overwrites the exam itself.** Capped at 5 open requests per client per submission (`HTTP 429` above cap).

---

## 3. Token Authentication, Attribution & Security Controls

| Control | Implementation |
| :--- | :--- |
| **Per-client Bearer tokens** | `MCP_TOKENS=gemini-cli:<tok1>,app-agent:<tok2>,inspector:<tok3>` (each client name `^[a-z0-9_-]{2,32}$`, each token `>= 24` chars). |
| **Fail-closed startup** | `mcp-service/config.py` raises `RuntimeError` at import time if `MCP_TOKENS` is empty, malformed, contains short placeholders, or has duplicates. |
| **Constant-time check** | `mcp-service/auth.py` compares the `Authorization: Bearer` header against **every** configured token using `hmac.compare_digest` with no early exit; returns `401` + `WWW-Authenticate: Bearer realm="examvault-mcp"` on failure. |
| **Audit attribution** | Middleware attaches the matched client name to `scope["state"]["mcp_client"]` (used for `requested_by` and structured logs); **token values are never logged**. |
| **Rate limiting** | Sliding-window in-memory limiter (`MCP_RATE_LIMIT_PER_MIN=60` per client token; `10/min` per IP on `/agent/chat`), returning `429` + `Retry-After: 60`. |
| **Edge internal guard** | Nginx blocks `/internal/*` with `403`, and `submission-review-service` enforces fail-closed `X-Internal-Token` (`hmac.compare_digest`). |
| **Transport encryption** | `compose.https.yaml` terminates TLS via Caddy (`caddy:2.11.9-alpine`) with automatic Let's Encrypt certificates, HTTP->HTTPS redirect, and HSTS (`max-age=31536000`). |

**Token Rotation:** Generate a new token (`python3 -c "import secrets; print(secrets.token_urlsafe(32))"`), update `MCP_TOKENS` in `.env`, and run `docker compose up -d mcp-service`.

---

## 4. Client Setup Guides

### 4.1 Gemini CLI (Primary External AI Client)

1. Ensure Node.js 20+ is installed, then install Gemini CLI:
   ```bash
   npm install -g @google/gemini-cli
   ```
2. Set your MCP client token in your shell (never commit it):
   ```powershell
   $env:EXAMVAULT_MCP_TOKEN = "<your-gemini-cli-token-from-.env>"
   ```
3. Register the ExamVault Streamable HTTP server via CLI (or edit `~/.gemini/settings.json`):
   ```bash
   gemini mcp add -t http examvault https://<YOUR_DOMAIN>/mcp -H "Authorization: Bearer ${EXAMVAULT_MCP_TOKEN}"
   ```
   Or merge into `~/.gemini/settings.json` (use `http://localhost:8080/mcp` for local testing):
   ```json
   {
     "mcpServers": {
       "examvault": {
         "httpUrl": "https://<YOUR_DOMAIN>/mcp",
         "headers": {
           "Authorization": "Bearer ${EXAMVAULT_MCP_TOKEN}"
         },
         "timeout": 30000
       }
     }
   }
   ```
4. Launch `gemini`, sign in with your Google account, and run `/mcp` to verify `examvault` shows **Ready** with **3 tools**.
5. Demo prompts:
   - `"Find verified CSE363 exams"`
   - `"What is the status of submission 1?"`
   - `"Ask a reviewer to re-check submission 1 because question 2's answer looks wrong"`

### 4.2 MCP Inspector (Protocol Verification UI)
```bash
npx @modelcontextprotocol/inspector
```
Select **Streamable HTTP**, enter URL `https://<YOUR_DOMAIN>/mcp` (or `http://localhost:8080/mcp`), add header `Authorization: Bearer <inspector-token>`, and click **Connect**.

### 4.3 Optional In-App "Ask ExamVault AI" Agent
Set a free Google AI Studio key (`GEMINI_API_KEY=...`) in `.env` and restart `mcp-service`. The **Ask ExamVault AI** panel automatically appears below the Student Archive table and calls `POST /agent/chat`, which bridges Gemini function calling to ExamVault's own `/mcp` endpoint using the `app-agent` Bearer token. Leave `GEMINI_API_KEY` empty to keep the panel hidden (`503 agent disabled`).

---

## 5. Deploying HTTPS + MCP on AWS Academy Learner Lab

1. **Open TCP 443 on `examvault-ec2-sg`:**
   ```bash
   aws ec2 authorize-security-group-ingress \
     --group-id sg-03874531fd5e462fe \
     --protocol tcp --port 443 --cidr 0.0.0.0/0
   ```
2. **Generate strong `MCP_TOKENS` in `~/examvault/.env` on EC2**, then detect the EC2 IP and configure `<dashed-ip>.sslip.io`:
   ```bash
   cd ~/examvault
   ./scripts/set_public_domain.sh
   docker compose -f compose.yaml -f compose.aws.yaml -f compose.https.yaml up -d --build
   ```
   *(Note: Because `sslip.io` is not on the Public Suffix List, Let's Encrypt shares its global certificate rate limit across `*.sslip.io`. If you ever encounter a rate-limit error in `docker compose logs caddy`, re-run with `./scripts/set_public_domain.sh --suffix nip.io` or use the Azure deployment's dedicated `*.cloudapp.azure.com` FQDN.)*
3. **After every 4-hour Learner Lab EC2 stop/start:** Re-run `./scripts/set_public_domain.sh` and `docker compose -f compose.yaml -f compose.aws.yaml -f compose.https.yaml up -d caddy mcp-service` because the dynamic IPv4 changes.

---

## 6. Verification Matrix (M1–M7)

| Test ID | Verification Goal | Status | Notes |
| :--- | :--- | :---: | :--- |
| **M1** | `tools/list` returns exact 3 tools (`search_exams`, `check_solution_status`, `request_solution_review`) | **PASS (Local)** | Verified by `scripts/mcp_smoke_test.py` |
| **M2** | Missing and invalid Bearer tokens rejected with `HTTP 401` | **PASS (Local)** | Verified by `scripts/mcp_smoke_test.py` |
| **M3** | `search_exams` includes Verified exams (with valid `%PDF-` `download_url`) and excludes Pending | **PASS (Local)** | Verified by `scripts/mcp_smoke_test.py` |
| **M4** | `check_solution_status` returns `Pending` without `object_key`, and `isError=True` on nonexistent ID | **PASS (Local)** | Verified by `scripts/mcp_smoke_test.py` |
| **M5** | `request_solution_review` creates Open request attributed to client name; reviewer resolves via API/UI | **PASS (Local)** | Verified by `scripts/mcp_smoke_test.py` |
| **M6** | External `/internal/review-requests` blocked with `403`; `mcp-service` cannot resolve `postgres`/`document-service`; burst triggers `429` | **PASS (Local)** | Verified live against Docker Compose stack |
| **M7** | Live cloud HTTPS (`https://<fqdn>/mcp`) + Gemini CLI tool invocation screenshots | Pending live cloud run | Run `mcp_smoke_test.py --url https://<fqdn>/mcp` + `gemini` |

---

## 7. Honest Limitations
- Static per-client Bearer tokens are used instead of full OAuth 2.1 Dynamic Client Registration (appropriate for a student MVP without an external IdP).
- Any valid MCP token holder can inspect the status metadata (excluding `object_key` and PDF bytes) of non-public submissions via `check_solution_status`.
- Sliding-window rate-limit counters live in `mcp-service` process memory and reset on container restart.
