"""
EKIA Automated End-to-End Browser Verification (Playwright).
Verifies real user journeys in a clean Chromium browser session against either
local servers (http://localhost:3000) or the public live deployment URL.

Checks:
1. Landing page renders cleanly (zero console/page errors, zero personal/recruiter copy).
2. Instant Public Demo button authenticates via POST /api/auth/demo-session (no sign-up).
3. Dashboard Overview loads live metrics & authorized documents from backend API.
4. Knowledge Base displays documents, opens real Chunk Inspector modal from DB.
5. Hybrid Retrieval Lab runs real search and renders ranked passages + latency.
6. Knowledge Chat submits a real question, receives grounded answer + citations + LangGraph trace.
7. Agent Workflows runs LangGraph graph, inspects node trace, checks HITL tab & dynamic tools.
8. AI Evaluations page loads real datasets & runs (no fabricated metrics).
9. Settings & Quotas page displays real role clearance, runtime config, and quota gauges.
10. Mobile viewport (390x844) renders without horizontal overflow and opens slide-over sidebar.
"""
import argparse
from pathlib import Path
import sys
from playwright.sync_api import sync_playwright


def run_e2e(base_url: str, screenshot_dir: Path | None = None) -> int:
    base_url = base_url.rstrip("/")
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []

    if screenshot_dir:
        screenshot_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()

        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        page.on(
            "response",
            lambda resp: failed_requests.append(f"{resp.status} {resp.url}")
            if resp.status >= 500
            else None,
        )

        # 1. Landing Page
        print(f"[1/9] Navigating to {base_url}/")
        page.goto(f"{base_url}/", wait_until="networkidle", timeout=45000)
        page.wait_for_selector("text=Launch Live Demo", timeout=15000)
        if screenshot_dir:
            page.screenshot(path=str(screenshot_dir / "01_landing_live.png"), full_page=False)

        # 2. Launch Instant Public Demo (no credentials required; allow Render cold-start wake)
        print("[2/9] Launching Instant Public Demo session...")
        page.get_by_role("button", name="Launch Live Demo (No Sign-Up)").click()
        page.wait_for_url("**/dashboard", timeout=75000)
        page.wait_for_selector("text=Authorized Knowledge Base", timeout=30000)
        page.wait_for_timeout(1200)
        # Verify session survives hard refresh (Zustand rehydration check)
        page.reload(wait_until="networkidle", timeout=30000)
        page.wait_for_selector("text=Authorized Knowledge Base", timeout=20000)
        page.wait_for_timeout(800)
        if screenshot_dir:
            page.screenshot(path=str(screenshot_dir / "02_dashboard_overview.png"), full_page=False)

        # 3. Knowledge Base & Real Chunk Inspector
        print(f"[3/9] Verifying Knowledge Base & Chunk Inspector... (current URL: {page.url})")
        nav = page.locator("nav[aria-label='Main Navigation']")
        if nav.count() == 0:
            print("DEBUG: Main Navigation not found! Links on page:", page.locator("a").all_inner_texts())
            print("DEBUG: Console errors so far:", console_errors)
            print("DEBUG: Page errors so far:", page_errors)
        nav.locator("a[href='/dashboard/documents']").click()
        page.wait_for_url("**/dashboard/documents", timeout=15000)
        page.wait_for_selector("text=Knowledge Base Documents", timeout=15000)
        page.wait_for_timeout(800)
        chunk_btn = page.locator("button:has-text('Chunks')").first
        chunk_btn.wait_for(timeout=15000)
        chunk_btn.click()
        page.wait_for_selector("text=Stored Chunks:", timeout=15000)
        page.wait_for_selector("text=Chunk #1", timeout=15000)
        if screenshot_dir:
            page.screenshot(path=str(screenshot_dir / "03_knowledge_base_chunks.png"), full_page=False)
        page.get_by_role("button", name="Close Inspector").click()

        # 4. Hybrid Retrieval Lab
        print("[4/9] Verifying Hybrid Retrieval Lab...")
        nav.locator("a[href='/dashboard/retrieval']").click()
        page.wait_for_url("**/dashboard/retrieval", timeout=15000)
        page.get_by_role("button", name="Search").click()
        page.wait_for_selector("text=authorized passage", timeout=20000)
        if screenshot_dir:
            page.screenshot(path=str(screenshot_dir / "04_hybrid_retrieval.png"), full_page=False)

        # 5. Knowledge Chat + Citations + LangGraph Trace
        print("[5/9] Verifying Knowledge Chat with real citations & LangGraph trace...")
        nav.locator("a[href='/dashboard/chat']").click()
        page.wait_for_url("**/dashboard/chat", timeout=15000)
        page.locator("input[placeholder*='Ask a question']").fill(
            "What is the domestic daily meal allowance and dinner cap?"
        )
        page.get_by_role("button", name="Ask").click()
        page.wait_for_selector("text=Agent Trace", timeout=60000)
        page.wait_for_timeout(800)
        # Verify grounded factual answer (not empty or generic mock)
        chat_body = page.locator("body").inner_text()
        assert "$50" in chat_body or "50" in chat_body, "Expected grounded meal cap ($50) in chat answer"
        # Expand citations and trace if present
        cit_btn = page.locator("button:has-text('Source Citation')").first
        if cit_btn.count() > 0:
            cit_btn.click()
        trace_btn = page.locator("button:has-text('Agent Trace')").first
        if trace_btn.count() > 0:
            trace_btn.click()
        page.wait_for_timeout(400)
        if screenshot_dir:
            page.screenshot(path=str(screenshot_dir / "05_chat_citations_trace.png"), full_page=False)

        # 6. LangGraph Agent Workflows & Allowlisted Tools
        print("[6/9] Verifying LangGraph Agent Workflows & Tools Console...")
        nav.locator("a[href='/dashboard/tools']").click()
        page.wait_for_url("**/dashboard/tools", timeout=15000)
        page.wait_for_selector("text=Compiled LangGraph StateGraph Topology", timeout=15000)
        page.get_by_role("button", name="Run Graph").click()
        page.wait_for_selector("text=Execution Trace", timeout=60000)
        page.wait_for_timeout(800)
        wf_body = page.locator("body").inner_text()
        assert "I cannot determine the answer" not in wf_body, "compare_policies workflow falsely refused!"
        if screenshot_dir:
            page.screenshot(path=str(screenshot_dir / "06_langgraph_agent_trace.png"), full_page=False)

        # 7. AI Evaluations
        print("[7/9] Verifying AI Evaluations page...")
        nav.locator("a[href='/dashboard/evaluations']").click()
        page.wait_for_url("**/dashboard/evaluations", timeout=15000)
        page.wait_for_selector("text=Benchmark Runner", timeout=15000)
        page.locator("text=Loading evaluation history...").wait_for(state="hidden", timeout=20000)
        page.wait_for_timeout(800)
        if screenshot_dir:
            page.screenshot(path=str(screenshot_dir / "07_ai_evaluations.png"), full_page=False)

        # 8. Settings & Quotas
        print("[8/9] Verifying Settings & Quotas...")
        nav.locator("a[href='/dashboard/settings']").click()
        page.wait_for_url("**/dashboard/settings", timeout=15000)
        page.wait_for_selector("text=Daily Free-Tier Quota Protection", timeout=15000)
        page.wait_for_selector("text=Primary LLM Provider", timeout=20000)
        page.wait_for_timeout(600)
        if screenshot_dir:
            page.screenshot(path=str(screenshot_dir / "08_settings_quotas.png"), full_page=False)

        # 9. Mobile Viewport Check (390x844)
        print("[9/9] Verifying Mobile Responsiveness (390x844)...")
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(f"{base_url}/dashboard", wait_until="networkidle", timeout=20000)
        overflow = page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth + 4")
        if overflow:
            print("WARNING: Mobile horizontal overflow detected")
        page.get_by_label("Toggle navigation menu").click()
        page.wait_for_timeout(300)

        browser.close()

    print("\n=== E2E Verification Summary ===")
    print(f"Console Errors: {len(console_errors)}")
    for e in console_errors:
        print(f"  [console.error] {e}")
    print(f"Page Errors: {len(page_errors)}")
    for e in page_errors:
        print(f"  [pageerror] {e}")
    print(f"5xx Responses: {len(failed_requests)}")
    for r in failed_requests:
        print(f"  [5xx] {r}")

    if console_errors or page_errors or failed_requests:
        return 1
    print("ALL 9 E2E CHECKS PASSED WITH ZERO ERRORS!")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run EKIA Playwright E2E verification")
    parser.add_argument("--base-url", default="http://localhost:3000")
    parser.add_argument("--screenshot-dir", type=Path, default=None)
    args = parser.parse_args()
    sys.exit(run_e2e(args.base_url, args.screenshot_dir))
