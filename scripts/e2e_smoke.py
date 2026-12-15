"""Browser smoke test + README screenshots (Playwright driving the installed Microsoft Edge).

Prereq: backend serving the built frontend, e.g.  cd backend; python -m uvicorn app.main:app --port 8000
Run:    backend\\.venv\\Scripts\\python scripts\\e2e_smoke.py [--base http://localhost:8000] [--shots docs/screenshots]
Exit code 1 if any check fails. Console errors and failed network requests count as failures.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

WIDTHS = {"desktop-1440": (1440, 900), "laptop-1280": (1280, 800), "tablet-768": (768, 1024), "mobile-390": (390, 844)}
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def overflow(page) -> int:
    return page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")


def ask(page, q: str) -> dict:
    box = page.get_by_role("textbox").first
    box.fill(q)
    with page.expect_response(lambda r: r.url.endswith("/api/ask"), timeout=30000) as resp:
        box.press("Enter")
    page.wait_for_load_state("networkidle")
    return resp.value.json()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--shots", default="docs/screenshots")
    ap.add_argument("--no-shots", action="store_true")
    a = ap.parse_args()
    shots = Path(a.shots)
    shots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        for label, (w, h) in WIDTHS.items():
            ctx = browser.new_context(viewport={"width": w, "height": h})
            page = ctx.new_page()
            errors: list[str] = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 and "/api/" in r.url and r.status != 429 and "/api/ask" not in r.url else None)
            page.goto(a.base + "/#/")
            page.wait_for_load_state("networkidle")
            check(f"{label}: home renders composer", page.get_by_role("textbox").count() >= 1)
            try:
                page.wait_for_function("document.body.innerText.toLowerCase().includes('demo planner') || document.body.innerText.includes('Live LLM')", timeout=8000)
                badge = True
            except Exception:
                badge = False
            check(f"{label}: execution-mode badge visible", badge)
            if not a.no_shots:
                page.screenshot(path=str(shots / f"{label}-home.png"))
            ask(page, "What is net revenue by region?")
            page.wait_for_selector("svg.recharts-surface", timeout=15000)
            check(f"{label}: chart rendered", page.locator("svg.recharts-surface").count() >= 1)
            check(f"{label}: table rows", page.locator("table tbody tr").count() >= 4)
            check(f"{label}: no horizontal overflow (ask)", overflow(page) <= 1, str(overflow(page)))
            if not a.no_shots:
                page.screenshot(path=str(shots / f"{label}-answer.png"), full_page=True)
            if label == "desktop-1440":
                ask(page, "What about only Electronics?")
                page.wait_for_timeout(500)
                check("follow-up keeps context (chip mentions Electronics)", page.get_by_text("Electronics", exact=False).count() >= 1)
                body = ask(page, "delete all customers")
                page.wait_for_timeout(500)
                check("unsafe request refused by the API (outcome=refused)", body.get("outcome") == "refused", str(body.get("outcome")))
                check("refusal shown in the UI", page.get_by_text("refused", exact=False).count() >= 1)
                if not a.no_shots:
                    page.screenshot(path=str(shots / "desktop-1440-refusal.png"), full_page=True)
            for route in ("schema", "audit", "evaluation", "saved"):
                page.goto(f"{a.base}/#/{route}")
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(300)
                check(f"{label}: /{route} no overflow", overflow(page) <= 1, str(overflow(page)))
                if not a.no_shots:
                    page.screenshot(path=str(shots / f"{label}-{route}.png"), full_page=(label == "desktop-1440"))
                if route == "audit" and label == "desktop-1440":
                    check("audit lists the requests made above", page.locator("table tbody tr").count() >= 3)
            check(f"{label}: no console errors / failed API calls", not errors, "; ".join(errors[:3]))
            ctx.close()
        browser.close()
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
