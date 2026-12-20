#!/usr/bin/env python3
"""End-to-end MCP verification script for ExamVault (local HTTP or cloud HTTPS).

Verifies all CSE363 AI Agent & MCP Bonus requirements:
  M1   tools/list returns exact 3 tools (search_exams, check_solution_status, request_solution_review)
  M2   Missing / invalid Bearer tokens return HTTP 401 on /mcp
  M2b  Read-only token (role=readonly) succeeds on read tools and is DENIED on request_solution_review
  M3   search_exams returns Verified submission B (with %PDF- download_url) and excludes Pending A
  M4   check_solution_status returns Pending for A (no object_key) and isError=True for nonexistent ID
  M5   request_solution_review creates Open request attributed to caller; reviewer resolves it; MCP reflects Resolved
  M5b  Per-user data isolation: a second student token CANNOT see Caller 1's review requests
  M6   External /internal/review-requests blocked with HTTP 403 at Nginx (+ optional HTTP 429 burst check)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
from typing import Any

import httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

EXPECTED_TOOLS = {
    "search_exams",
    "check_solution_status",
    "request_solution_review",
}


def check(condition: bool, message: str) -> None:
    if not condition:
        print(f"FAIL: {message}", file=sys.stderr)
        sys.exit(1)
    print(f"PASS: {message}")


def _parse_tool_result(result: Any) -> dict[str, Any]:
    if getattr(result, "structuredContent", None) and isinstance(result.structuredContent, dict):
        return result.structuredContent
    text_parts = [
        getattr(item, "text", "")
        for item in (getattr(result, "content", None) or [])
        if getattr(item, "text", None)
    ]
    raw = "\n".join(text_parts).strip()
    return json.loads(raw) if raw else {}


async def run_tests(
    mcp_url: str,
    token: str,
    expected_client: str | None,
    readonly_token: str,
    second_token: str,
    base_url: str,
    passcode: str,
    rate_limit_test: bool,
) -> None:
    base = base_url.rstrip("/")
    sample_pdf = (
        Path(__file__).resolve().parent.parent
        / "docs"
        / "samples"
        / "CSE363_Sample_Midterm_2026.pdf"
    )
    pdf_bytes = sample_pdf.read_bytes()
    rev_headers = {"X-Reviewer-Passcode": passcode} if passcode else {}

    async with httpx.AsyncClient(timeout=20.0) as http:
        resp_a = await http.post(
            f"{base}/api/submissions",
            data={
                "course_code": "CSE363",
                "semester": "Fall 2026",
                "exam_type": "Quiz 1",
                "display_title": "MCP Smoke Test Pending Exam A",
            },
            files={"file": ("pending_a.pdf", pdf_bytes, "application/pdf")},
        )
        check(resp_a.status_code == 201, f"Setup uploaded Pending submission A (HTTP {resp_a.status_code})")
        sub_a_id = int(resp_a.json()["id"])

        resp_b = await http.post(
            f"{base}/api/submissions",
            data={
                "course_code": "CSE363",
                "semester": "Fall 2026",
                "exam_type": "Midterm",
                "display_title": "MCP Smoke Test Verified Exam B",
            },
            files={"file": ("verified_b.pdf", pdf_bytes, "application/pdf")},
        )
        check(resp_b.status_code == 201, f"Setup uploaded submission B (HTTP {resp_b.status_code})")
        sub_b_id = int(resp_b.json()["id"])

        patch_b = await http.patch(
            f"{base}/api/submissions/{sub_b_id}",
            headers=rev_headers,
            json={
                "status": "Verified",
                "reviewer_note": "Verified during MCP smoke test.",
            },
        )
        check(patch_b.status_code == 200, f"Setup published submission B as Verified (HTTP {patch_b.status_code})")

        # M2: Unauthenticated and wrong-token requests must receive HTTP 401
        r_no_auth = await http.post(
            mcp_url,
            headers={"Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        check(r_no_auth.status_code == 401, f"M2: Missing Bearer token rejected with 401 (got {r_no_auth.status_code})")

        r_bad_auth = await http.post(
            mcp_url,
            headers={
                "Authorization": "Bearer wrong-token-000000000000000000000",
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        check(r_bad_auth.status_code == 401, f"M2: Invalid Bearer token rejected with 401 (got {r_bad_auth.status_code})")

        # M6: Edge Nginx blocks /internal/* externally
        r_internal = await http.post(
            f"{base}/internal/review-requests",
            json={"submission_id": sub_a_id, "message": "Should be blocked", "requested_by": "attacker"},
        )
        check(r_internal.status_code == 403, f"M6: External /internal/review-requests blocked with 403 (got {r_internal.status_code})")

    # Primary student MCP client (M1, M3, M4, M5)
    req_id = 0
    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {token}"},
        timeout=20.0,
    ) as mcp_http:
        async with streamable_http_client(mcp_url, http_client=mcp_http) as (
            read_stream,
            write_stream,
            _get_session_id,
        ):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()

                # M1
                listed = await session.list_tools()
                tool_names = {tool.name for tool in listed.tools}
                check(
                    tool_names == EXPECTED_TOOLS,
                    f"M1: tools/list returned exact 3 tools: {sorted(tool_names)}",
                )

                # M3
                search_res = await session.call_tool(
                    "search_exams",
                    {"course_code": "cse363", "limit": 50},
                )
                check(not search_res.isError, "M3: search_exams succeeded without error")
                search_data = _parse_tool_result(search_res)
                returned_ids = {int(item["submission_id"]) for item in search_data.get("items", [])}
                check(
                    sub_b_id in returned_ids and sub_a_id not in returned_ids,
                    f"M3: search_exams includes Verified #{sub_b_id} and excludes Pending #{sub_a_id}",
                )
                item_b = next(i for i in search_data["items"] if int(i["submission_id"]) == sub_b_id)
                async with httpx.AsyncClient(timeout=15.0) as dl_http:
                    dl = await dl_http.get(item_b["download_url"])
                check(
                    dl.status_code == 200 and dl.content.startswith(b"%PDF-"),
                    f"M3: download_url ({item_b['download_url']}) returned 200 OK with %PDF- bytes",
                )

                # M4
                status_a = await session.call_tool("check_solution_status", {"submission_id": sub_a_id})
                check(not status_a.isError, f"M4: check_solution_status(#{sub_a_id}) succeeded")
                status_a_data = _parse_tool_result(status_a)
                check(
                    status_a_data.get("status") == "Pending"
                    and status_a_data.get("is_published") is False
                    and "object_key" not in status_a_data,
                    f"M4: Submission #{sub_a_id} is Pending, is_published=False, object_key omitted",
                )

                missing_res = await session.call_tool("check_solution_status", {"submission_id": 999999})
                check(
                    bool(missing_res.isError),
                    "M4: Nonexistent submission_id=999999 returned MCP isError=True",
                )

                # M5: create review request as Caller 1
                req_msg = "Question 2 answer looks wrong, please re-check"
                req_res = await session.call_tool(
                    "request_solution_review",
                    {"submission_id": sub_a_id, "message": req_msg},
                )
                check(not req_res.isError, f"M5: request_solution_review(#{sub_a_id}) succeeded")
                req_data = _parse_tool_result(req_res)
                req_id = int(req_data["id"])
                check(
                    req_data.get("status") == "Open"
                    and bool(req_data.get("requested_by"))
                    and (expected_client is None or req_data.get("requested_by") == expected_client),
                    f"M5: Review request #{req_id} created Open, requested_by='{req_data.get('requested_by')}'",
                )

    # M5b: Per-user data scoping — Caller 2 (different student token) must NOT see Caller 1's request
    if second_token:
        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {second_token}"},
            timeout=20.0,
        ) as mcp_http2:
            async with streamable_http_client(mcp_url, http_client=mcp_http2) as (
                r2,
                w2,
                _,
            ):
                async with ClientSession(r2, w2) as session2:
                    await session2.initialize()
                    s2 = await session2.call_tool("check_solution_status", {"submission_id": sub_a_id})
                    check(not s2.isError, "M5b: Second user check_solution_status succeeded")
                    s2_data = _parse_tool_result(s2)
                    leaked = [r for r in s2_data.get("review_requests", []) if int(r["id"]) == req_id]
                    check(
                        len(leaked) == 0,
                        f"M5b: Per-user isolation enforced — second user CANNOT see Caller 1's request #{req_id}",
                    )

    # M2b: Read-only token least privilege — read succeeds, write DENIED
    if readonly_token:
        async with httpx.AsyncClient(
            headers={"Authorization": f"Bearer {readonly_token}"},
            timeout=20.0,
        ) as mcp_ro:
            async with streamable_http_client(mcp_url, http_client=mcp_ro) as (
                r_ro,
                w_ro,
                _,
            ):
                async with ClientSession(r_ro, w_ro) as session_ro:
                    await session_ro.initialize()
                    ro_read = await session_ro.call_tool("search_exams", {"course_code": "CSE363"})
                    check(not ro_read.isError, "M2b: Read-only token permitted on search_exams")
                    ro_write = await session_ro.call_tool(
                        "request_solution_review",
                        {"submission_id": sub_a_id, "message": "Read-only token must be denied"},
                    )
                    check(
                        bool(ro_write.isError),
                        "M2b: Least-privilege enforced — read-only token DENIED on request_solution_review",
                    )

    # Reviewer resolves Caller 1's request, and Caller 1 sees Resolved status via MCP
    async with httpx.AsyncClient(timeout=15.0) as rev_http:
        list_r = await rev_http.get(
            f"{base}/api/submissions/review-requests",
            headers=rev_headers,
        )
        check(list_r.status_code == 200, "M5: Reviewer listed /api/submissions/review-requests (200)")
        req_ids = {int(r["id"]) for r in list_r.json().get("items", [])}
        check(req_id in req_ids, f"M5: Review request #{req_id} visible in Reviewer Queue API")

        resolve_r = await rev_http.patch(
            f"{base}/api/submissions/review-requests/{req_id}",
            headers=rev_headers,
            json={
                "status": "Resolved",
                "resolution_note": "Checked Q2 and confirmed solution.",
            },
        )
        check(
            resolve_r.status_code == 200 and resolve_r.json().get("status") == "Resolved",
            f"M5: Reviewer resolved request #{req_id}",
        )

    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {token}"},
        timeout=20.0,
    ) as mcp_http3:
        async with streamable_http_client(mcp_url, http_client=mcp_http3) as (
            r3,
            w3,
            _,
        ):
            async with ClientSession(r3, w3) as session3:
                await session3.initialize()
                status_after = await session3.call_tool("check_solution_status", {"submission_id": sub_a_id})
                after_data = _parse_tool_result(status_after)
                matching_reqs = [
                    r for r in after_data.get("review_requests", []) if int(r["id"]) == req_id
                ]
                check(
                    bool(matching_reqs) and matching_reqs[0].get("status") == "Resolved",
                    f"M5: Caller 1 check_solution_status(#{sub_a_id}) reflects Resolved request #{req_id}",
                )

    if rate_limit_test:
        print("INFO: Running sliding-window rate-limit check (expecting HTTP 429)...")
        got_429 = False
        async with httpx.AsyncClient(
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json, text/event-stream",
            },
            timeout=10.0,
        ) as rl_http:
            for _ in range(65):
                r = await rl_http.post(
                    mcp_url,
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                )
                if r.status_code == 429:
                    got_429 = True
                    break
        check(got_429, "Rate limit enforced: burst exceeded limit and received HTTP 429")

    print("\nALL EXAMVAULT MCP SMOKE TESTS PASSED.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ExamVault MCP end-to-end smoke tests.")
    parser.add_argument("--url", default="http://localhost:8080/mcp", help="MCP Streamable HTTP URL")
    parser.add_argument(
        "--token",
        default=os.getenv("EXAMVAULT_MCP_TOKEN", ""),
        help="Primary student Bearer token (or set EXAMVAULT_MCP_TOKEN)",
    )
    parser.add_argument(
        "--expected-client",
        default=None,
        help="Expected client name for requested_by assertion",
    )
    parser.add_argument(
        "--readonly-token",
        default=os.getenv("EXAMVAULT_MCP_READONLY_TOKEN", ""),
        help="Optional readonly role token to verify write-tool denial (M2b)",
    )
    parser.add_argument(
        "--second-token",
        default=os.getenv("EXAMVAULT_MCP_SECOND_TOKEN", ""),
        help="Optional second student token to verify per-user data isolation (M5b)",
    )
    parser.add_argument("--base-url", default="http://localhost:8080", help="ExamVault web base URL")
    parser.add_argument(
        "--passcode",
        default=os.getenv("REVIEWER_PASSCODE", ""),
        help="Reviewer passcode (or set REVIEWER_PASSCODE)",
    )
    parser.add_argument(
        "--rate-limit-test",
        action="store_true",
        help="Send a burst of 65 authenticated requests to verify HTTP 429 rate limiting",
    )
    args = parser.parse_args()

    if not args.token:
        print("ERROR: Provide --token or set EXAMVAULT_MCP_TOKEN.", file=sys.stderr)
        sys.exit(2)

    asyncio.run(
        run_tests(
            mcp_url=args.url,
            token=args.token,
            expected_client=args.expected_client,
            readonly_token=args.readonly_token,
            second_token=args.second_token,
            base_url=args.base_url,
            passcode=args.passcode,
            rate_limit_test=args.rate_limit_test,
        )
    )


if __name__ == "__main__":
    main()
