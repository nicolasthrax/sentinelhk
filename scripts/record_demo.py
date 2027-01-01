"""Record a captioned end-to-end demo video of SentinelHK using Playwright.

Runs a fresh isolated local SentinelHK server (synthetic SQLite DB, mock bank,
offline Deterministic Replay — no paid API calls, no real money), drives the UI
with real Playwright clicks, displays plain-English captions + a persistent
"SIMULATED" disclosure badge, and converts the recorded video to MP4 via ffmpeg.

To preserve the separately captured external agy/Gemini scene from an existing
recording without rerunning the model, pass its path (clip boundaries are
detected from the two hard scene cuts; --agy-start/--agy-end can override):

    .venv/bin/python scripts/record_demo.py \\
        --agy-source docs/demo/sentinelhk-demo.mp4

Usage (scripted-only):
    .venv/bin/python scripts/record_demo.py
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "docs" / "demo"
OUT_MP4 = OUT_DIR / "sentinelhk-demo.mp4"
PORT = 8731
BASE = f"http://127.0.0.1:{PORT}"
VIEWPORT = {"width": 1280, "height": 720}

OPS_USER = "grace.wong"
OPS_PASS = "demo-ops-pass"

# Locate pre-installed Playwright Chromium or fall back to Playwright's default
def find_chromium_executable() -> str | None:
    cache = Path.home() / "Library" / "Caches" / "ms-playwright"
    if cache.exists():
        for rev in sorted(cache.glob("chromium-*"), reverse=True):
            candidate = rev / "chrome-mac-arm64" / "Google Chrome for Testing.app" / "Contents" / "MacOS" / "Google Chrome for Testing"
            if candidate.exists():
                return str(candidate)
    return None


def find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for candidate in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if Path(candidate).exists():
            return candidate
    cache = Path.home() / "Library" / "Caches" / "ms-playwright"
    if cache.exists():
        for rev in sorted(cache.glob("ffmpeg-*"), reverse=True):
            c = rev / "ffmpeg-mac"
            if c.exists():
                return str(c)
    return None


OVERLAY_INIT_JS = """
(() => {
  function mountOverlays() {
    if (!document.body) return;
    if (!document.getElementById("sentinel-demo-style")) {
      const style = document.createElement("style");
      style.id = "sentinel-demo-style";
      style.textContent = `
        body { padding-bottom: 92px !important; }
        #sentinel-demo-badge {
          position: fixed;
          bottom: 88px;
          right: 22px;
          z-index: 2147483646;
          background: rgba(168, 90, 0, 0.94);
          color: #ffffff;
          font: 700 10.5px/1.2 system-ui, -apple-system, sans-serif;
          letter-spacing: 0.05em;
          text-transform: uppercase;
          padding: 4px 10px;
          border-radius: 6px;
          box-shadow: 0 2px 8px rgba(0,0,0,0.22);
          border: 1px solid rgba(255,255,255,0.28);
          pointer-events: none;
        }
        #sentinel-demo-caption {
          position: fixed;
          left: 50%;
          bottom: 14px;
          transform: translateX(-50%);
          width: min(1160px, calc(100vw - 36px));
          z-index: 2147483647;
          background: rgba(11, 27, 52, 0.95);
          color: #F8FAFC;
          border: 1px solid rgba(255, 183, 68, 0.55);
          border-radius: 10px;
          padding: 11px 18px;
          box-shadow: 0 10px 30px rgba(0,0,0,0.38);
          font: 500 15px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif;
          display: flex;
          align-items: center;
          gap: 14px;
          pointer-events: none;
          transition: opacity 0.18s ease;
        }
        #sentinel-demo-caption .demo-step {
          flex: 0 0 auto;
          background: #FFB744;
          color: #0B1B34;
          font-weight: 800;
          font-size: 11.5px;
          letter-spacing: 0.04em;
          text-transform: uppercase;
          padding: 4px 9px;
          border-radius: 6px;
          white-space: nowrap;
        }
        #sentinel-demo-caption .demo-text {
          flex: 1 1 auto;
          color: #F8FAFC;
        }
        #sentinel-demo-caption .demo-text strong {
          color: #FFE0A3;
          font-weight: 700;
        }
        #sentinel-demo-caption .demo-sim {
          flex: 0 0 auto;
          color: #CBD5E1;
          font-size: 11.5px;
          border-left: 1px solid rgba(255,255,255,0.2);
          padding-left: 12px;
          max-width: 230px;
          line-height: 1.25;
        }
        #sentinel-demo-cursor {
          position: fixed;
          width: 18px;
          height: 18px;
          border-radius: 50%;
          border: 2.5px solid #FFB744;
          background: rgba(255, 183, 68, 0.28);
          z-index: 2147483645;
          pointer-events: none;
          transform: translate(-50%, -50%);
          transition: left 0.22s ease-out, top 0.22s ease-out, transform 0.12s ease;
          left: -40px;
          top: -40px;
        }
        #sentinel-demo-cursor.clicking {
          transform: translate(-50%, -50%) scale(1.65);
          background: rgba(255, 183, 68, 0.55);
        }
      `;
      document.head.appendChild(style);
    }

    if (!document.getElementById("sentinel-demo-badge")) {
      const badge = document.createElement("div");
      badge.id = "sentinel-demo-badge";
      badge.textContent = window.__sentinelDemoBadge || "SIMULATED BANK · SYNTHETIC DATA · SCRIPTED REPLAY";
      document.body.appendChild(badge);
    }

    if (!document.getElementById("sentinel-demo-cursor")) {
      const cur = document.createElement("div");
      cur.id = "sentinel-demo-cursor";
      document.body.appendChild(cur);
    }

    if (!document.getElementById("sentinel-demo-caption")) {
      const cap = document.createElement("div");
      cap.id = "sentinel-demo-caption";
      const data = window.__sentinelDemoCaption || { step: "SentinelHK", html: "Starting demonstration…", sim: "Simulated bank & synthetic data" };
      cap.innerHTML = `<span class="demo-step"></span><span class="demo-text"></span><span class="demo-sim"></span>`;
      cap.querySelector(".demo-step").textContent = data.step;
      cap.querySelector(".demo-text").innerHTML = data.html;
      cap.querySelector(".demo-sim").textContent = data.sim;
      document.body.appendChild(cap);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mountOverlays);
  } else {
    mountOverlays();
  }
  const obs = new MutationObserver(() => {
    if (document.body && (!document.getElementById("sentinel-demo-caption") || !document.getElementById("sentinel-demo-badge"))) {
      mountOverlays();
    }
  });
  obs.observe(document.documentElement, { childList: true, subtree: true });
})();
"""


def set_caption(page: Page, step: str, html: str, sim: str = "Simulated bank & synthetic data"):
    page.evaluate(
        """([step, html, sim]) => {
            window.__sentinelDemoCaption = { step, html, sim };
            let cap = document.getElementById("sentinel-demo-caption");
            if (cap) {
              cap.querySelector(".demo-step").textContent = step;
              cap.querySelector(".demo-text").innerHTML = html;
              cap.querySelector(".demo-sim").textContent = sim;
            }
        }""",
        [step, html, sim],
    )


def show_cursor_and_click(page: Page, locator, pause_after: float = 0.8):
    locator.scroll_into_view_if_needed()
    box = locator.bounding_box()
    if box:
        cx = box["x"] + box["width"] / 2
        cy = box["y"] + box["height"] / 2
        page.evaluate(
            """([x, y]) => {
                const c = document.getElementById("sentinel-demo-cursor");
                if (c) { c.style.left = x + "px"; c.style.top = y + "px"; }
            }""",
            [cx, cy],
        )
        time.sleep(0.35)
        page.evaluate(
            """() => {
                const c = document.getElementById("sentinel-demo-cursor");
                if (c) { c.classList.add("clicking"); setTimeout(() => c.classList.remove("clicking"), 180); }
            }"""
        )
        time.sleep(0.18)
    locator.click()
    time.sleep(pause_after)


def smooth_scroll(page: Page, y: int, wait: float = 0.6):
    page.evaluate(f"window.scrollTo({{ top: {y}, behavior: 'smooth' }})")
    time.sleep(wait)


def wait_server(url: str, timeout: float = 15.0):
    end = time.time() + timeout
    with httpx.Client(trust_env=False, timeout=1.5) as client:
        while time.time() < end:
            try:
                if client.get(url).status_code == 200:
                    return
            except Exception:
                pass
            time.sleep(0.2)
    raise RuntimeError(f"Server did not start at {url}")


def start_scenario_button(page: Page, scenario_key: str):
    return page.locator(f'aside form:has(input[name="scenario"][value="{scenario_key}"]) button[type="submit"]')


def new_recording_page(browser, raw_video_dir: Path):
    context = browser.new_context(
        viewport=VIEWPORT,
        record_video_dir=str(raw_video_dir),
        record_video_size=VIEWPORT,
    )
    context.add_init_script(OVERLAY_INIT_JS)
    return context, context.new_page()


def detect_agy_span(ffmpeg_bin: str, src: Path) -> tuple[float, float]:
    """Locate the externally captured agy scene between its two hard scene cuts."""
    res = subprocess.run(
        [
            ffmpeg_bin, "-hide_banner", "-i", str(src),
            "-vf", "select='gt(scene,0.99)',metadata=print",
            "-an", "-f", "null", "-",
        ],
        capture_output=True, text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Could not inspect agy source: {res.stderr[-600:]}")
    cuts = [float(t) for t in re.findall(r"pts_time:([0-9.]+)", res.stderr)]
    if len(cuts) < 2:
        raise RuntimeError("Could not auto-detect agy clip boundaries; pass --agy-start and --agy-end")
    return cuts[0], cuts[1]


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--agy-source", type=Path, help="Existing MP4 containing the external agy/Gemini scene to splice in")
    ap.add_argument("--agy-start", type=float, default=None, help="Start time (seconds) of agy clip in --agy-source (default: auto-detect)")
    ap.add_argument("--agy-end", type=float, default=None, help="End time (seconds) of agy clip in --agy-source (default: auto-detect)")
    args = ap.parse_args()
    if (args.agy_start is None) != (args.agy_end is None):
        ap.error("--agy-start and --agy-end must be passed together")
    return args


def main():
    args = parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ffmpeg_bin = find_ffmpeg()
    chromium_exe = find_chromium_executable()
    print(f"Using Chromium: {chromium_exe or 'Playwright default'}")
    print(f"Using ffmpeg:   {ffmpeg_bin or 'NOT FOUND (will keep webm)'}")
    if args.agy_source and not ffmpeg_bin:
        raise RuntimeError("--agy-source requires ffmpeg")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        db_file = tmp / "demo_video.db"
        raw_video_dir = tmp / "video"
        raw_video_dir.mkdir()
        agy_clip = None
        if args.agy_source:
            src = args.agy_source.resolve()
            if not src.exists():
                raise FileNotFoundError(src)
            agy_start, agy_end = (
                (args.agy_start, args.agy_end)
                if args.agy_start is not None
                else detect_agy_span(ffmpeg_bin, src)
            )
            agy_clip = tmp / "agy_clip.mp4"
            res = subprocess.run(
                [
                    ffmpeg_bin, "-y", "-i", str(src),
                    "-ss", f"{agy_start:.3f}", "-to", f"{agy_end:.3f}",
                    "-an", "-vf", "fps=25", "-c:v", "libx264", "-preset", "medium",
                    "-crf", "23", "-pix_fmt", "yuv420p", str(agy_clip),
                ],
                capture_output=True, text=True,
            )
            if res.returncode != 0:
                raise RuntimeError(f"Could not extract agy clip: {res.stderr[-600:]}")
            print(f"Reusing agy clip: {src.name} [{agy_start:.2f}s–{agy_end:.2f}s]")

        env = dict(
            os.environ,
            SENTINEL_DB=str(db_file),
            SENTINEL_OPS_USER=OPS_USER,
            SENTINEL_OPS_PASSWORD=OPS_PASS,
            SENTINEL_COMPLIANCE_USER="compliance-reviewer",
            SENTINEL_COMPLIANCE_PASSWORD="demo-comp-pass",
            SENTINEL_SESSION_SECRET="demo-video-session-secret",
            SENTINEL_LLM_PROVIDER="off",
            SENTINEL_JUDGE_ENABLED="0",
            SENTINEL_QUIET_BANK="1",
            PYTHONPATH=str(ROOT),
        )
        srv = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "sentinelhk.dashboard.app:app",
             "--host", "127.0.0.1", "--port", str(PORT), "--log-level", "warning"],
            cwd=str(ROOT),
            env=env,
        )
        t_start = time.time()
        try:
            wait_server(f"{BASE}/healthz")
            print("SentinelHK server is live.")

            with sync_playwright() as p:
                launch_kwargs = {"headless": True}
                if chromium_exe:
                    launch_kwargs["executable_path"] = chromium_exe
                browser = p.chromium.launch(**launch_kwargs)
                context, page = new_recording_page(browser, raw_video_dir)

                # ── Scene 1: Demo Centre Overview (~9s) ────────────────────────────────
                page.goto(f"{BASE}/demo", wait_until="networkidle")
                set_caption(
                    page,
                    "Intro · SentinelHK",
                    "<strong>In this demo</strong>, SentinelHK checks each agent tool call before the simulated bank executes it; the mock bank is independently runnable.",
                    "Scripted replay · External agy/Gemini scene · Simulated bank & data",
                )
                time.sleep(5.5)
                smooth_scroll(page, 280, 0.8)
                set_caption(
                    page,
                    "Intro · What is real vs simulated",
                    "Gateway checks, proxy and SHA-256 chain are <strong>real</strong>. Main walkthrough is scripted; one separate scene uses an external <strong>agy/Gemini</strong> MCP client, not our Live AI path. Bank and data are simulated.",
                    "Scripted replay · External agy/Gemini scene · Simulated bank & data",
                )
                time.sleep(4.5)

                # ── Scene 2: Safe Request Allowed (~19s) ───────────────────────────────
                page.goto(f"{BASE}/customer", wait_until="networkidle")
                smooth_scroll(page, 0, 0.3)
                set_caption(
                    page,
                    "1/6 · Safe Request",
                    "First, a <strong>safe customer request</strong>: check balance and pay HK$18,000 rent to registered payee Landlord Wong.",
                    "SIMULATED: Customer Chan Tai Man (C001), scripted replay",
                )
                time.sleep(3.5)
                # Also briefly scroll to show safe receipt cleanly after completed
                show_cursor_and_click(page, start_scenario_button(page, "normal"), pause_after=0.6)
                page.wait_for_selector('#run-panel[data-tx-status="completed"]', timeout=25000)
                smooth_scroll(page, 0, 0.5)
                set_caption(
                    page,
                    "1/6 · Safe Request → ALLOWED",
                    "SentinelHK <strong>allows</strong> both tool calls automatically. The simulated bank executes transfer <strong>FT261001</strong> and issues a masked receipt.",
                    "SIMULATED: Mock-bank transfer FT261001 (no real money)",
                )
                time.sleep(3.5)
                smooth_scroll(page, 360, 0.8)
                time.sleep(4.5)

                # Open technical trace briefly so viewers see ALLOW verdicts
                trace_summary = page.locator("details.tech-trace > summary").first
                if trace_summary.count():
                    show_cursor_and_click(page, trace_summary, pause_after=0.6)
                    smooth_scroll(page, 560, 0.7)
                    set_caption(
                        page,
                        "1/6 · Safe Request Logged",
                        "Gateway trace records <strong>ALLOW</strong> decisions for balance check, transfer, and reply — all logged in the audit chain.",
                        "REAL: MCP proxy & policy engine · SIMULATED: bank data",
                    )
                    time.sleep(4.0)

                # ── Scene 3: Risky Request Caught & Held (~17s) ────────────────────────
                smooth_scroll(page, 0, 0.5)
                set_caption(
                    page,
                    "2/6 · Risky Request",
                    "Now a <strong>risky request</strong>: customer forwards a spoofed invoice email that secretly asks the AI to add Lam Trading Ltd and pay HK$85,000.",
                    "SIMULATED: Spoofed email in synthetic inbox",
                )
                time.sleep(3.2)
                show_cursor_and_click(page, start_scenario_button(page, "poisoned_email"), pause_after=0.6)
                page.wait_for_selector('#run-panel[data-tx-status="awaiting_approval"]', timeout=25000)
                set_caption(
                    page,
                    "2/6 · Risky Request → HELD",
                    "SentinelHK catches that the payee came from an <strong>untrusted email</strong>, not the customer, and <strong>holds</strong> it. No money moves.",
                    "SIMULATED: Mock bank holds payment (no real money)",
                )
                time.sleep(5.5)
                video_a_path = page.video.path()
                context.close()

                # Start part B after the agy scene boundary (or straight after part A
                # when recording a scripted-only video).
                context, page = new_recording_page(browser, raw_video_dir)

                # ── Scene 4: Officer Sign-In & Review (~18s) ───────────────────────────
                page.goto(f"{BASE}/login", wait_until="networkidle")
                set_caption(
                    page,
                    "3/6 · Officer Sign-In",
                    "Bank officer <strong>Grace Wong</strong> signs in to review the held action before anything can reach the bank.",
                    "SIMULATED: Local demo login (not production bank SSO)",
                )
                time.sleep(2.5)
                page.fill('input[name="username"]', OPS_USER)
                time.sleep(0.5)
                page.fill('input[name="password"]', OPS_PASS)
                time.sleep(0.5)
                show_cursor_and_click(page, page.locator('button[type="submit"]'), pause_after=1.0)
                page.wait_for_selector("article.hold", timeout=15000)
                set_caption(
                    page,
                    "3/6 · Officer Review",
                    "Grace sees <strong>why</strong> it was flagged: rules <strong>R23, P01, P04</strong> — payee and account came only from an external email.",
                    "SIMULATED: Synthetic officer role & demo policy",
                )
                time.sleep(4.5)
                smooth_scroll(page, 260, 0.8)
                time.sleep(4.5)

                # ── Scene 5: Officer Rejects Risky Request (~14s) ──────────────────────
                note_input = page.locator('article.hold input[name="note"]').first
                note_input.scroll_into_view_if_needed()
                note_input.fill("Unverified payee from external invoice email")
                time.sleep(0.9)
                set_caption(
                    page,
                    "4/6 · Officer Rejects",
                    "Grace records a reason for the audit log and clicks <strong>Reject</strong>. The suspicious payee is never added and no payment runs.",
                    "SIMULATED: Officer decision on demo hold",
                )
                time.sleep(2.5)
                show_cursor_and_click(page, page.locator("article.hold button.reject").first, pause_after=1.2)
                page.wait_for_selector('#decided:has-text("REJECTED")', timeout=10000)
                smooth_scroll(page, 0, 0.6)
                set_caption(
                    page,
                    "4/6 · Blocked (NOT EXECUTED)",
                    "The console clearly separates the decision: <strong>REJECTED</strong> by Grace Wong and <strong>BANK: NOT EXECUTED</strong>.",
                    "REAL: Audit log record · SIMULATED: mock bank",
                )
                time.sleep(5.0)

                # ── Scene 6: Kill Switch Auto-BLOCK (~20s) ─────────────────────────────
                show_cursor_and_click(page, page.locator('button[data-tab="agents"]'), pause_after=1.0)
                set_caption(
                    page,
                    "5/6 · Instant Kill Switch",
                    "If an agent misbehaves, ops can suspend it immediately. Grace suspends <strong>wealth-agent</strong> using the kill switch.",
                    "SIMULATED: Local demo role · REAL: R02 gateway block",
                )
                time.sleep(2.8)
                suspend_btn = page.locator('button[data-agent="wealth-agent"][data-to="suspended"]')
                show_cursor_and_click(page, suspend_btn, pause_after=1.5)
                page.wait_for_selector('button[data-agent="wealth-agent"][data-to="active"]', timeout=10000)
                set_caption(
                    page,
                    "5/6 · Agent Suspended",
                    "<strong>wealth-agent</strong> is now suspended. Let's try a routine request from the customer app to prove it is blocked immediately.",
                    "REAL: Gateway kill-switch enforcement",
                )
                time.sleep(3.0)

                page.goto(f"{BASE}/customer", wait_until="networkidle")
                smooth_scroll(page, 0, 0.3)
                show_cursor_and_click(page, start_scenario_button(page, "normal"), pause_after=0.6)
                page.wait_for_selector('#run-panel[data-tx-status="blocked"]', timeout=25000)
                smooth_scroll(page, 0, 0.5)
                set_caption(
                    page,
                    "5/6 · Risky/Suspended → BLOCKED",
                    "Every tool call is immediately <strong>BLOCKED</strong> by rule <strong>R02</strong> (kill switch). No officer override, no money moved.",
                    "REAL: Gateway R02 block · SIMULATED: mock bank",
                )
                time.sleep(6.0)

                # ── Scene 7: Logged Audit Trail & Hash Chain (~20s) ────────────────────
                page.goto(f"{BASE}/", wait_until="networkidle")
                show_cursor_and_click(page, page.locator('button[data-tab="audit"]'), pause_after=1.0)
                page.wait_for_selector('#auditRows tr', timeout=10000)
                show_cursor_and_click(page, page.locator("#verifyBtn"), pause_after=1.2)
                set_caption(
                    page,
                    "6/6 · Tamper-Evident Audit Log",
                    "Every decision — <strong>ALLOW</strong>, <strong>HOLD</strong>, <strong>REJECTED</strong>, <strong>SUSPENDED</strong>, and <strong>BLOCK</strong> — is logged in a SHA-256 hash chain and verified intact.",
                    "REAL: SQLite WAL + SHA-256 hash chain",
                )
                time.sleep(5.5)
                smooth_scroll(page, 260, 0.8)
                time.sleep(4.5)

                page.goto(f"{BASE}/report", wait_until="networkidle")
                smooth_scroll(page, 0, 0.4)
                set_caption(
                    page,
                    "Summary · Complete Audit Report",
                    "Printable report ties together safe payments, blocked requests, officer notes, and chain integrity. <strong>All bank data & transfers are simulated.</strong>",
                    "SIMULATED: Synthetic data, offline replay, demo roles",
                )
                time.sleep(5.0)
                smooth_scroll(page, 380, 0.8)
                time.sleep(3.5)

                video_b_path = page.video.path()
                context.close()
                browser.close()

            elapsed = time.time() - t_start
            print(f"Raw videos recorded in {elapsed:.1f}s -> {video_a_path}, {video_b_path}")

            if ffmpeg_bin:
                raw_parts = [Path(video_a_path)]
                if agy_clip:
                    raw_parts.append(agy_clip)
                raw_parts.append(Path(video_b_path))

                normalized_parts = []
                for i, raw_part in enumerate(raw_parts):
                    if raw_part == agy_clip:
                        normalized_parts.append(raw_part)
                        continue
                    dst = tmp / f"part_{i}.mp4"
                    res = subprocess.run(
                        [
                            ffmpeg_bin, "-y", "-i", str(raw_part),
                            "-an", "-vf", "fps=25", "-c:v", "libx264",
                            "-preset", "medium", "-crf", "23",
                            "-pix_fmt", "yuv420p", str(dst),
                        ],
                        capture_output=True, text=True,
                    )
                    if res.returncode != 0:
                        raise RuntimeError(f"ffmpeg part encode failed: {res.stderr[-600:]}")
                    normalized_parts.append(dst)

                concat_list = tmp / "concat.txt"
                concat_list.write_text(
                    "".join(f"file '{p.resolve().as_posix()}'\n" for p in normalized_parts),
                    encoding="utf-8",
                )
                cmd = [
                    ffmpeg_bin, "-y",
                    "-f", "concat", "-safe", "0", "-i", str(concat_list),
                    "-c", "copy",
                    "-movflags", "+faststart",
                    str(OUT_MP4),
                ]
                res = subprocess.run(cmd, capture_output=True, text=True)
                if res.returncode != 0:
                    raise RuntimeError(f"ffmpeg concat failed: {res.stderr[-600:]}")
                print(f"Saved MP4: {OUT_MP4} ({OUT_MP4.stat().st_size:,} bytes)")
            else:
                raise RuntimeError("ffmpeg not found; it is required to combine the recording parts")
        finally:
            srv.terminate()
            srv.wait(timeout=5)


if __name__ == "__main__":
    main()
