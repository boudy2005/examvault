# ExamVault Bonus 1 — AI Agent & MCP Integration (CSE363 10-Mark Bonus)

This bonus implements all three required components from the official **CSE363 Project Bonus: AI Agent & MCP Integration** guide:

1. **Remote HTTPS MCP Server (`mcp-service`)** exposing **3 real-data tools** (2 read, 1 write) over **Streamable HTTP** (`/mcp`) behind **Caddy automatic TLS on port 443**, protected by per-user/per-role Bearer token authentication.
2. **In-App AI Agent (`Ask ExamVault AI`)** inside ExamVault that **discovers tools dynamically from `/mcp` at runtime** (zero hard-coded functions), runs a multi-step tool-calling loop, wraps tool outputs as untrusted data, and displays every tool call transparently in the UI without exposing tokens.
3. **Multi-Client Portability:** The exact same remote `/mcp` endpoint works with **the in-app AI agent**, **Claude (Custom Connector)**, and **OpenAI Codex (`~/.codex/config.toml`)** (plus **Gemini CLI** as an instructor-approvable alternative).

---

## 1. Architecture & Authentication Boundaries

```mermaid
flowchart LR
    subgraph Clients["Three Clients (Same HTTPS /mcp Server)"]
        Agent["1. In-App AI Agent<br/>(/agent/chat -> /mcp)"]
        Claude["2. Claude Custom Connector<br/>(Anthropic Cloud)"]
        Codex["3. OpenAI Codex / Gemini CLI<br/>(CLI MCP Client)"]
    end

    Caddy["Caddy Reverse Proxy<br/>TCP 443 TLS (Let's Encrypt)"]
    Nginx["Nginx (frontend:80)<br/>Blocks /internal/* (403)"]
    MCP["mcp-service (:8004, appuser)<br/>AUTH: Per-User/Role Bearer Tokens<br/>frontend-net ONLY"]
    APIs["catalog-service (:8002) &<br/>submission-review-service (:8001)<br/>AUTH: X-Internal-Token"]
    DB[("postgres (:5432) &<br/>document-service (:8003)<br/>backend-net ONLY")]

    Agent --> Caddy
    Claude --> Caddy
    Codex --> Caddy
    Caddy --> Nginx --> MCP --> APIs --> DB
```

*(Full multi-cloud + MCP architecture source: [`docs/bonus_architecture.mmd`](bonus_architecture.mmd))*

**Defense-in-Depth Highlights:**
- `mcp-service` attaches **only** to `frontend-net` — it **never** connects directly to PostgreSQL (`5432`) or `document-service` (`8003`).
- Only `TCP 443` (and `TCP 80` for HTTP->HTTPS ACME redirects, plus restricted operator `TCP 22`) is open in the Security Group / NSG; ports `5432` and `8001`–`8004` stay internal.
- Every layer enforces its own auth boundary: **Bearer tokens with roles** at `mcp-service`, **`X-Internal-Token`** between backend services, and **`X-Reviewer-Passcode`** for human reviewers.

---

## 2. MCP Tools Reference (Name, Read/Write, Role, Input Schema)

Endpoint: **`https://<YOUR_DOMAIN>/mcp`** (Streamable HTTP, `stateless_http=True`, `json_response=True`).

| Tool Name | Access Type | Allowed Roles | Description | Input Schema (Typed Pydantic / JSON Schema) |
| :--- | :---: | :--- | :--- | :--- |
| **`search_exams`** | Read | `readonly`, `student`, `reviewer` | Searches reviewer-verified exams in `catalog-service` and returns download/version URLs (never exposes Pending/Rejected files). | `{"type":"object","properties":{"course_code":{"type":["string","null"],"maxLength":32},"semester":{"type":["string","null"],"maxLength":32},"exam_type":{"type":["string","null"],"maxLength":64},"query":{"type":["string","null"],"maxLength":100},"limit":{"type":"integer","minimum":1,"maximum":50,"default":20}}}` |
| **`check_solution_status`** | Read (Scoped) | `readonly`, `student`, `reviewer` | Returns submission status, version, reviewer note, and **caller-scoped** `review_requests` (omits `object_key`). Non-reviewers only see their own requests. | `{"type":"object","required":["submission_id"],"properties":{"submission_id":{"type":"integer","minimum":1}}}` |
| **`request_solution_review`** | Write (Create) | `student`, `reviewer` *(denied for `readonly`)* | Creates an `Open` human review request in `review_db.review_requests` attributed to the authenticated caller (max 5 open per caller/submission). Never alters the exam itself. | `{"type":"object","required":["submission_id","message"],"properties":{"submission_id":{"type":"integer","minimum":1},"message":{"type":"string","minLength":10,"maxLength":1000}}}` |

---

## 3. Authentication, Per-User Scoping & Security Controls

| Requirement (Bonus Section 4) | ExamVault Implementation |
| :--- | :--- |
| **Token required on every request** | Pure ASGI `BearerAuthMiddleware` (`mcp-service/auth.py`) enforces `Authorization: Bearer <token>` on `/mcp`. Missing or invalid tokens return **`HTTP 401`** + `WWW-Authenticate: Bearer realm="examvault-mcp"`. |
| **Per-user & per-role mapping** | `MCP_TOKENS` maps each unique token (`>= 24` chars) to `(client_name, role)` using `name:role:token` format (`readonly`, `student`, `reviewer`). `mcp-service/config.py` **fails closed** on startup if tokens are missing, weak, or duplicated. |
| **Per-user data isolation** | `check_solution_status` passes `requested_by=<caller>` to PostgreSQL (`GET /internal/submissions/{id}/status?requested_by=<caller>`) for all non-reviewer callers, so one user (`claude-user`) can never read another user's (`codex-user` or `app-agent`) review requests. |
| **Least-privilege read/write split** | `demo-readonly` (`role=readonly`) can run `search_exams` and `check_solution_status` but is **denied** (`ToolError`) on `request_solution_review`. |
| **Server-side input validation** | Validated both in FastMCP Pydantic schemas AND independently on `submission-review-service` (`extra="forbid"`, integer bounds, length bounds `10..1000`, regex `^[a-z0-9_-]{2,32}$`). |
| **Untrusted tool-output defense** | The in-app agent wraps every MCP tool return value inside an `untrusted_tool_result` envelope with an explicit security instruction so prompt injections inside exam titles/notes are ignored. |
| **Secret protection** | Zero secrets committed to Git; `.env` is gitignored; `.env.example` provides placeholders; tokens are never logged. |
| **Structured tool-call logging** | Every invocation logs `tool=<name> caller=<client> role=<role> status=<ok|denied|error>` without printing Bearer tokens. |
| **Rate limiting** | Sliding-window limiter (`60/min` per client token on `/mcp`; `10/min` per IP on `/agent/chat`) returning **`HTTP 429`** + `Retry-After: 60`. |

### Generating Strong Tokens
```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```
Put four distinct tokens into `.env` (never commit `.env`):
```dotenv
MCP_TOKENS=claude-user:student:<tok1>,codex-user:student:<tok2>,app-agent:student:<tok3>,demo-readonly:readonly:<tok4>
```
To rotate any token, update `MCP_TOKENS` in `.env` and run `docker compose up -d mcp-service`.

---

## 4. Running Locally & Deploying Over HTTPS (Port 443)

### Local Run (HTTP on `http://localhost:8080/mcp`)
```bash
cp .env.example .env
# Edit .env: set strong DB passwords, INTERNAL_API_TOKEN, REVIEWER_PASSCODE,
# MCP_TOKENS (4 tokens >= 24 chars), and GEMINI_API_KEY (or OPENAI_API_KEY) for the in-app agent.
docker compose up -d --build
docker compose ps
```

### Remote HTTPS Deployment (Standard Port 443 with Caddy)
- **Option A — Azure VM (Recommended for stable Claude/Codex connector URL):**
  Azure provides a permanent static IP + free `*.eastus.cloudapp.azure.com` FQDN (no 4-hour IP rotation and no shared `sslip.io` rate limit):
  ```bash
  ./scripts/set_public_domain.sh --domain <vm_fqdn>
  docker compose -f compose.yaml -f compose.azure.yaml -f compose.https.yaml up -d --build
  ```
- **Option B — AWS Academy Learner Lab EC2:**
  1. Open TCP `443` on `examvault-ec2-sg`:
     ```bash
     aws ec2 authorize-security-group-ingress \
       --group-id sg-03874531fd5e462fe \
       --protocol tcp --port 443 --cidr 0.0.0.0/0
     ```
  2. Set `<dashed-ip>.sslip.io` (or `--suffix nip.io` if `sslip.io` hits a Let's Encrypt rate limit) and launch Caddy:
     ```bash
     ./scripts/set_public_domain.sh
     docker compose -f compose.yaml -f compose.aws.yaml -f compose.https.yaml up -d --build
     ```
  3. Re-run `./scripts/set_public_domain.sh` + `up -d caddy mcp-service` after every 4-hour Learner Lab EC2 restart.

---

## 5. Connecting All Three Clients

### 5.1 Application AI Agent (`Ask ExamVault AI`)
1. Configure **either** a free Google AI Studio key (`GEMINI_API_KEY`, `GEMINI_MODEL=gemini-2.5-flash`) **or** any OpenAI-compatible provider (`OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL` — works with OpenAI, Groq free tier, OpenRouter, or local Ollama) in `.env`, plus an `app-agent:student:<token>` entry in `MCP_TOKENS`.
2. Open `https://<YOUR_DOMAIN>` (or `http://localhost:8080`). The **Ask ExamVault AI** panel appears automatically below the archive.
3. Click **"Try multi-step MCP demo prompt"** (or type: *"Search verified CSE363 exams, check the status of the top match, and request a human review to verify Question 2"*).
4. The agent discovers tools from `/mcp` at runtime via `session.list_tools()`, executes **3 chained MCP tool calls** (`search_exams` -> `check_solution_status` -> `request_solution_review`), and displays the step-by-step **Tool Call Trace** right in the UI.
5. Open **Reviewer Queue** to see the new request under **AI agent review requests** (`Requested by: app-agent`) and click **Mark resolved**.

### 5.2 Claude as a Custom Connector (Anthropic Cloud)
1. Confirm your remote HTTPS endpoint is live on standard port `443` (`https://<YOUR_DOMAIN>/mcp`) with a valid Let's Encrypt certificate.
2. In Claude (**Settings -> Connectors -> Add custom connector**):
   - **Name:** `ExamVault`
   - **Remote MCP server URL:** `https://<YOUR_DOMAIN>/mcp`
   - **Authentication:** Add custom request header `Authorization` with value `Bearer <claude-user-token>` (fixed credential; do not use OAuth).
3. Enable the `ExamVault` connector in a new Claude chat and prompt:
   - *"Search ExamVault for verified CSE363 exams, check submission #1's status, and request a human review if anything looks pending."*
4. *(Notes: Free Claude accounts allow one custom connector; to edit a connector URL after an AWS IP change, remove and re-add it — or host on Azure's permanent `*.cloudapp.azure.com` FQDN.)*

### 5.3 OpenAI Codex as an MCP Client
Export your dedicated Codex token as an environment variable (never write the token directly in `config.toml`):
```bash
export EXAMVAULT_MCP_TOKEN="your-codex-token-here"
```
Add to `~/.codex/config.toml`:
```toml
[mcp_servers.examvault]
url = "https://<YOUR_DOMAIN>/mcp"
bearer_token_env_var = "EXAMVAULT_MCP_TOKEN"
```
Run `codex`, execute `/mcp` to confirm `examvault` is connected with all 3 tools, and ask Codex to search exams and check submission status.

### 5.4 Gemini CLI (Alternative Client — Request Instructor Approval if Codex Is Unavailable)
```bash
npm install -g @google/gemini-cli
export EXAMVAULT_MCP_TOKEN="your-gemini-cli-token-here"
gemini mcp add -t http examvault https://<YOUR_DOMAIN>/mcp -H "Authorization: Bearer ${EXAMVAULT_MCP_TOKEN}"
```
Launch `gemini`, run `/mcp` to confirm **3 tools Ready**, and run the multi-step prompts.

---

## 6. Automated Verification & Demo Video Shot List

### Automated Verification (`scripts/mcp_smoke_test.py`)
```bash
python scripts/mcp_smoke_test.py \
  --url https://<YOUR_DOMAIN>/mcp \
  --base-url https://<YOUR_DOMAIN> \
  --token "$CLAUDE_TOKEN" \
  --expected-client claude-user \
  --second-token "$CODEX_TOKEN" \
  --readonly-token "$READONLY_TOKEN" \
  --passcode "$REVIEWER_PASSCODE" \
  --rate-limit-test
```

| Test ID | Check | Local Status |
| :--- | :--- | :---: |
| **M1** | `tools/list` returns exact 3 tools (`search_exams`, `check_solution_status`, `request_solution_review`) | **PASS** |
| **M2** | Missing and invalid Bearer tokens rejected with `HTTP 401` | **PASS** |
| **M2b** | `readonly` role allowed on `search_exams`, **DENIED** on `request_solution_review` | **PASS** |
| **M3** | `search_exams` includes Verified (valid `%PDF-` download) and excludes Pending | **PASS** |
| **M4** | `check_solution_status` omits `object_key` and returns `isError=True` for nonexistent ID | **PASS** |
| **M5** | `request_solution_review` attributed to caller; reviewer resolves in queue; MCP reflects Resolved | **PASS** |
| **M5b** | Per-user isolation: second student token **cannot** read Caller 1's review requests | **PASS** |
| **M6** | External `/internal/review-requests` returns `403`; `mcp-service` cannot resolve DB/doc; burst returns `429` | **PASS** |
| **M7** | Live remote HTTPS (`:443`) + Claude + Codex/Gemini CLI + in-app agent demo video | Pending live cloud run |

### Required Demo Video Shot List (Tokens Hidden, Tool Calls Visible)
1. **In-app AI Agent (`Ask ExamVault AI`):** Run the multi-step prompt showing runtime MCP tool discovery and chained tool calls (`search_exams` -> `check_solution_status` -> `request_solution_review`), then show the new request inside the **Reviewer Queue**.
2. **Claude Custom Connector:** Enable ExamVault connector (mask token!) and run a multi-step tool call in Claude chat with tool invocations expanded.
3. **Codex (or Instructor-Approved Gemini CLI):** Run `/mcp` showing the 3 tools and execute a tool call.
4. **Security Rejection Proof:** Run `curl -i -X POST https://<YOUR_DOMAIN>/mcp` with no/wrong token showing **`HTTP/2 401`**, plus optional `demo-readonly` token rejected on `request_solution_review`.

---

## 7. Troubleshooting Notes
- **Claude connector fails immediately:** Verify URL uses standard port `443` (`https://<domain>/mcp` with no `:8443`), valid non-self-signed TLS cert (`curl -vI https://<domain>/`), and exact header `Authorization: Bearer <token>`.
- **`mcp-service` exits on startup:** Check `docker compose logs mcp-service` — usually `MCP_TOKENS` still has `< 24`-char placeholder strings or duplicate tokens (fail-closed protection).
- **Let's Encrypt rate limit on `*.sslip.io`:** Re-run `./scripts/set_public_domain.sh --suffix nip.io` or host the HTTPS MCP endpoint on the Azure VM's dedicated `*.cloudapp.azure.com` FQDN.
- **In-app agent panel is hidden:** Set `GEMINI_API_KEY` (or `OPENAI_API_KEY`) and ensure an `app-agent` entry exists in `MCP_TOKENS`, then restart `mcp-service` (`docker compose up -d mcp-service`).

---

## 8. Final Self-Check (Bonus Guide Section 9)
- [x] MCP server has 3 tools (`search_exams`, `check_solution_status`, `request_solution_review`) — 2 read, 1 write.
- [x] Every tool has a clear name, LLM-readable description, and typed Pydantic input schema.
- [x] Remote HTTPS on port `443` via Caddy + Streamable HTTP (`/mcp`) ready for both AWS and Azure.
- [x] Missing/invalid tokens return `401`, read-only tokens blocked on writes, and per-user DB scoping enforced.
- [x] In-app AI agent discovers tools from `/mcp` at runtime and executes multi-step loops with visible tool traces.
- [x] README & docs include local setup, deployment, tool schemas, Claude connector steps, Codex `config.toml` snippet, and troubleshooting.
- [x] Zero secrets committed; `.env.example` updated.
- [ ] Record live HTTPS demo video (App Agent, Claude, Codex/approved alt, 401 rejection) after deploying to AWS/Azure.
