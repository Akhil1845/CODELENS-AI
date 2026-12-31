"""Isolated, SSRF-guarded Playwright browser automation runner."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import re
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from devops.health.checker import (
    detect_dns_rebinding,
    validate_external_url,
    validate_redirect_chain_url,
)
from shared.enums import EvidenceStatus
from shared.exceptions import PathTraversalError
from shared.utilities import safe_resolve_path

try:
    from PIL import Image, ImageChops  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - optional dependency
    Image = None
    ImageChops = None

_MIN_TIMEOUT_SECONDS = 1
_MAX_TIMEOUT_SECONDS = 60
_MAX_BROKEN_LINKS_CHECK = 25
_MAX_ROUTE_REDIRECT_HOPS = 5
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_MAX_CONCURRENT_BROWSER_RUNS = 4
_BROWSER_SEMAPHORE = asyncio.Semaphore(_MAX_CONCURRENT_BROWSER_RUNS)

VIEWPORT_PRESETS: dict[str, dict[str, int]] = {
    "desktop": {"width": 1440, "height": 900},
    "mobile": {"width": 390, "height": 844},
}

_CAPTCHA_MFA_RE = re.compile(
    r"(?i)\b(?:recaptcha|hcaptcha|turnstile|verify you are human|two-factor|2fa|mfa|one-time password)\b"
)

_UI_ERROR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("nextjs_runtime_error", re.compile(r"unhandled runtime error|__next_error__", re.IGNORECASE)),
    ("react_error_boundary", re.compile(r"something went wrong\.?\s*please try again", re.IGNORECASE)),
    ("http_404_page", re.compile(r"\b404\s*(?:not found|page not found)\b", re.IGNORECASE)),
    ("http_500_page", re.compile(r"\b500\s*internal server error\b", re.IGNORECASE)),
    ("traceback_leak", re.compile(r"traceback \(most recent call last\)", re.IGNORECASE)),
)


def check_playwright_capability(target_url: str | None = None) -> dict[str, Any]:
    """Report real Playwright runtime availability without fabricating browser checks."""
    has_playwright = importlib.util.find_spec("playwright") is not None
    if not has_playwright:
        return {
            "executed": False,
            "status": EvidenceStatus.NOT_IMPLEMENTED.value,
            "target_url": target_url,
            "reason": "Playwright Python package is not installed in this environment.",
        }
    return {
        "executed": False,
        "status": EvidenceStatus.CONFIGURATION_CONFIRMED.value,
        "target_url": target_url,
        "reason": "Playwright is installed; invoke explicitly against a running target URL.",
    }


def _detect_ui_errors(visible_text: str, *, html_len: int = 0) -> list[dict[str, str]]:
    """Inspect rendered page text for visible crash banners, tracebacks, or empty DOM."""
    findings: list[dict[str, str]] = []
    text = visible_text or ""
    if not text.strip() and html_len < 200:
        findings.append(
            {
                "type": "empty_dom",
                "detail": "Rendered page appears blank with minimal DOM content.",
            }
        )
        return findings
    for err_type, pattern in _UI_ERROR_PATTERNS:
        match = pattern.search(text)
        if match:
            findings.append({"type": err_type, "detail": match.group(0)[:160]})
    return findings


def enforce_artifact_retention(directory: Path | str, *, max_files: int = 50) -> int:
    """Prune oldest screenshot/diff artifacts inside directory beyond max_files."""
    target = Path(directory)
    if not target.exists() or not target.is_dir():
        return 0
    files = sorted(
        (p for p in target.iterdir() if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg"}),
        key=lambda p: p.stat().st_mtime,
    )
    removed = 0
    overflow = len(files) - max(1, int(max_files))
    if overflow > 0:
        for old_file in files[:overflow]:
            try:
                old_file.unlink()
                removed += 1
            except OSError:
                pass
    return removed


def compare_screenshots(
    baseline_path: Path | str,
    current_path: Path | str,
    *,
    allowed_dir: Path | str | None = None,
    threshold_ratio: float = 0.01,
    diff_output_name: str | None = None,
) -> dict[str, Any]:
    """Compare two screenshots for visual regression and optionally emit a diff image."""
    try:
        base = (
            safe_resolve_path(allowed_dir, baseline_path)
            if allowed_dir
            else Path(baseline_path).resolve()
        )
        curr = (
            safe_resolve_path(allowed_dir, current_path)
            if allowed_dir
            else Path(current_path).resolve()
        )
    except PathTraversalError as exc:
        return {
            "compared": False,
            "status": EvidenceStatus.BLOCKED.value,
            "error": str(exc),
        }

    if not base.is_file() or not curr.is_file():
        return {
            "compared": False,
            "status": EvidenceStatus.NOT_DETECTED.value,
            "error": "Baseline or current screenshot file does not exist.",
        }

    base_bytes = base.read_bytes()
    curr_bytes = curr.read_bytes()
    base_sha = hashlib.sha256(base_bytes).hexdigest()
    curr_sha = hashlib.sha256(curr_bytes).hexdigest()

    if base_sha == curr_sha:
        return {
            "compared": True,
            "status": EvidenceStatus.RUNTIME_VERIFIED.value,
            "identical": True,
            "diff_ratio": 0.0,
            "regression_detected": False,
            "baseline_sha256": base_sha,
            "current_sha256": curr_sha,
        }

    if Image is None or ImageChops is None:
        return {
            "compared": False,
            "status": EvidenceStatus.NOT_IMPLEMENTED.value,
            "identical": False,
            "baseline_sha256": base_sha,
            "current_sha256": curr_sha,
            "reason": (
                "Images differ by SHA-256, but Pillow is not installed to compute "
                "pixel-level visual regression ratio."
            ),
        }

    with Image.open(base) as img_a, Image.open(curr) as img_b:
        rgb_a = img_a.convert("RGB")
        rgb_b = img_b.convert("RGB")
        size_mismatch = rgb_a.size != rgb_b.size
        if size_mismatch:
            rgb_b = rgb_b.resize(rgb_a.size)
        diff = ImageChops.difference(rgb_a, rgb_b)
        raw_pixels = diff.tobytes()
        changed_channels = sum(1 for val in raw_pixels if val > 10)
        total_channels = max(len(raw_pixels), 1)
        diff_ratio = round(changed_channels / total_channels, 6)
        diff_path_str: str | None = None
        if diff_output_name and allowed_dir:
            try:
                diff_target = safe_resolve_path(allowed_dir, diff_output_name)
                diff_target.parent.mkdir(parents=True, exist_ok=True)
                diff.save(diff_target)
                diff_path_str = str(diff_target)
            except PathTraversalError:
                diff_path_str = None
        return {
            "compared": True,
            "status": EvidenceStatus.RUNTIME_VERIFIED.value,
            "identical": False,
            "size_mismatch": size_mismatch,
            "diff_ratio": diff_ratio,
            "threshold_ratio": threshold_ratio,
            "regression_detected": size_mismatch or diff_ratio > threshold_ratio,
            "diff_image_path": diff_path_str,
            "baseline_sha256": base_sha,
            "current_sha256": curr_sha,
        }


def _validate_auth_config(auth_config: dict[str, Any] | None) -> tuple[bool, str | None]:
    if not auth_config:
        return True, None
    if not auth_config.get("authorized", False):
        return (
            False,
            "Authentication flow testing requires explicit authorization (authorized=True).",
        )
    login_url = str(auth_config.get("login_url") or "").strip()
    if not login_url:
        return False, "auth_config.login_url is required for authentication flow testing."
    ok, err, _ = validate_external_url(login_url, allow_http=False, resolve_dns=True)
    if not ok:
        return False, f"Blocked auth login_url: {err}"
    for key in ("username_selector", "password_selector", "submit_selector"):
        if not str(auth_config.get(key) or "").strip():
            return False, f"auth_config.{key} is required for authentication flow testing."
    if not str(auth_config.get("username") or "") or not str(auth_config.get("password") or ""):
        return False, "auth_config.username and password must be supplied transiently at runtime."
    return True, None


def _is_checkable_link(href: str) -> bool:
    stripped = (href or "").strip()
    if not stripped or stripped.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
        return False
    return True


def _resolve_screenshot_path(
    screenshot_path: str | None,
    allowed_dir: Path | str | None,
) -> tuple[Path | None, str | None]:
    if not screenshot_path:
        return None, None
    if not allowed_dir:
        return None, "screenshot_dir must be configured to safely persist screenshots."
    try:
        resolved = safe_resolve_path(allowed_dir, screenshot_path)
    except PathTraversalError as exc:
        return None, str(exc)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    return resolved, None


async def _run_with_page(
    *,
    page: Any,
    context: Any,
    target_url: str,
    timeout_ms: int,
    check_links: bool,
    crawl_depth: int,
    max_pages: int,
    same_origin_only: bool,
    auth_config: dict[str, Any] | None,
    screenshot_file: Path | None,
    baseline_screenshot: Path | None,
    screenshot_dir: Path | str | None,
    diff_output_name: str | None,
    initial_ips: list[str],
    url_validator: Callable[[str], tuple[bool, str | None, list[str]]],
    link_prober: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    console_errors: list[str] = []
    js_errors: list[str] = []
    failed_requests: list[dict[str, Any]] = []
    blocked_requests: list[dict[str, str]] = []

    async def _route_guard(route: Any) -> None:
        req_url = route.request.url
        parsed = urlparse(req_url)
        if parsed.scheme in {"data", "blob"}:
            await route.continue_()
            return
        if parsed.scheme.lower() not in {"http", "https"}:
            blocked_requests.append(
                {"url": req_url, "reason": f"Disallowed scheme '{parsed.scheme}'."}
            )
            await route.abort()
            return
        ok, err, _ = url_validator(req_url)
        if not ok:
            blocked_requests.append({"url": req_url, "reason": err or "Blocked by SSRF guard."})
            await route.abort()
            return

        # Re-validate every server-side redirect hop so 3xx responses cannot bypass SSRF guards.
        if not callable(getattr(route, "fetch", None)) or not callable(
            getattr(route, "fulfill", None)
        ):
            await route.continue_()
            return

        current_url = req_url
        try:
            for _ in range(_MAX_ROUTE_REDIRECT_HOPS + 1):
                resp = await route.fetch(url=current_url, max_redirects=0)
                if resp.status in _REDIRECT_STATUS_CODES:
                    headers = getattr(resp, "headers", {}) or {}
                    location = headers.get("location") or headers.get("Location")
                    if location:
                        next_url = urljoin(current_url, location)
                        hop_ok, hop_err, _ = url_validator(next_url)
                        if not hop_ok:
                            blocked_requests.append(
                                {
                                    "url": next_url,
                                    "reason": f"Redirect blocked: {hop_err or 'Blocked by SSRF guard.'}",
                                }
                            )
                            await route.abort()
                            return
                        current_url = next_url
                        continue
                await route.fulfill(response=resp)
                return
            blocked_requests.append(
                {"url": current_url, "reason": "Exceeded maximum allowed redirect hops."}
            )
            await route.abort()
        except Exception as exc:
            blocked_requests.append(
                {"url": current_url, "reason": f"Route fetch failed: {type(exc).__name__}"}
            )
            await route.abort()

    async def _ws_guard(ws_route: Any) -> None:
        ws_url = str(getattr(ws_route, "url", ""))
        parsed = urlparse(ws_url)
        mapped_scheme = {"ws": "http", "wss": "https"}.get(parsed.scheme.lower())
        if not mapped_scheme or not parsed.hostname:
            blocked_requests.append(
                {"url": ws_url, "reason": "Blocked disallowed WebSocket URL."}
            )
            await ws_route.close()
            return
        http_equiv = parsed._replace(scheme=mapped_scheme).geturl()
        ok, err, _ = url_validator(http_equiv)
        if not ok:
            blocked_requests.append(
                {"url": ws_url, "reason": f"WebSocket blocked: {err or 'Blocked by SSRF guard.'}"}
            )
            await ws_route.close()
            return
        ws_route.connect_to_server()

    def _on_console(msg: Any) -> None:
        msg_type = getattr(msg, "type", "")
        if msg_type == "error":
            text = msg.text() if callable(getattr(msg, "text", None)) else str(getattr(msg, "text", ""))
            console_errors.append(str(text)[:400])

    def _on_pageerror(err: Any) -> None:
        js_errors.append(str(err)[:400])

    def _on_response(resp: Any) -> None:
        status = getattr(resp, "status", 0)
        if isinstance(status, int) and status >= 400:
            failed_requests.append(
                {
                    "url": str(getattr(resp, "url", ""))[:300],
                    "status": status,
                }
            )

    await context.route("**/*", _route_guard)
    if callable(getattr(context, "route_web_socket", None)):
        await context.route_web_socket("**/*", _ws_guard)
    page.on("console", _on_console)
    page.on("pageerror", _on_pageerror)
    page.on("response", _on_response)

    auth_result: dict[str, Any] = {"executed": False}
    if auth_config:
        login_url = str(auth_config["login_url"])
        await page.goto(login_url, timeout=timeout_ms, wait_until="domcontentloaded")
        login_text = await page.evaluate("() => document.body ? document.body.innerText : ''")
        if _CAPTCHA_MFA_RE.search(str(login_text or "")):
            return {
                "executed": True,
                "status": EvidenceStatus.BLOCKED.value,
                "target_url": target_url,
                "error": "CAPTCHA or MFA challenge detected; automated authentication stopped without bypassing.",
                "auth_flow": {"executed": True, "blocked_by_challenge": True},
                "blocked_requests": blocked_requests,
            }
        await page.fill(str(auth_config["username_selector"]), str(auth_config["username"]))
        await page.fill(str(auth_config["password_selector"]), str(auth_config["password"]))
        await page.click(str(auth_config["submit_selector"]), timeout=timeout_ms)
        success_selector = auth_config.get("success_selector")
        if success_selector:
            await page.wait_for_selector(str(success_selector), timeout=timeout_ms)
        post_auth_url = str(getattr(page, "url", login_url))
        ok, err = validate_redirect_chain_url(post_auth_url, allow_http=False)
        protected_accessible: bool | None = None
        protected_url = auth_config.get("protected_url")
        if ok and protected_url:
            p_ok, _, _ = url_validator(str(protected_url))
            if p_ok:
                p_resp = await page.goto(str(protected_url), timeout=timeout_ms, wait_until="domcontentloaded")
                p_status = getattr(p_resp, "status", None) if p_resp is not None else None
                protected_accessible = isinstance(p_status, int) and p_status < 400
        logout_clicked = False
        logout_selector = auth_config.get("logout_selector")
        if ok and logout_selector:
            await page.click(str(logout_selector), timeout=timeout_ms)
            logout_clicked = True
        auth_result = {
            "executed": True,
            "redirect_valid": ok,
            "error": err,
            "final_url": post_auth_url if ok else None,
            "protected_accessible": protected_accessible,
            "logout_executed": logout_clicked,
        }
        if not ok:
            return {
                "executed": True,
                "status": EvidenceStatus.BLOCKED.value,
                "target_url": target_url,
                "error": f"Post-login redirect blocked: {err}",
                "auth_flow": auth_result,
                "blocked_requests": blocked_requests,
            }

    nav_start = time.monotonic()
    response = await page.goto(target_url, timeout=timeout_ms, wait_until="domcontentloaded")
    load_duration_ms = round((time.monotonic() - nav_start) * 1000, 2)
    final_url = str(getattr(page, "url", target_url))
    redirect_ok, redirect_err, latest_ips = url_validator(final_url)
    if not redirect_ok:
        return {
            "executed": True,
            "status": EvidenceStatus.BLOCKED.value,
            "target_url": target_url,
            "final_url": final_url,
            "error": f"Redirect target blocked by SSRF guard: {redirect_err}",
            "blocked_requests": blocked_requests,
        }
    if (
        urlparse(final_url).hostname == urlparse(target_url).hostname
        and initial_ips
        and latest_ips
        and detect_dns_rebinding(initial_ips, latest_ips)
    ):
        return {
            "executed": True,
            "status": EvidenceStatus.BLOCKED.value,
            "target_url": target_url,
            "final_url": final_url,
            "error": "Potential DNS rebinding detected between validation and navigation.",
            "blocked_requests": blocked_requests,
        }

    status_code = getattr(response, "status", None) if response is not None else None
    title = await page.title()
    visible_text = await page.evaluate("() => document.body ? document.body.innerText : ''")
    html_content = await page.content()
    ui_errors = _detect_ui_errors(str(visible_text or ""), html_len=len(str(html_content or "")))

    broken_links: list[dict[str, Any]] = []
    links_checked = 0
    pages_crawled = 1
    if check_links:
        target_origin = f"{urlparse(final_url).scheme}://{urlparse(final_url).netloc}".lower()
        raw_hrefs = await page.evaluate(
            "() => Array.from(document.querySelectorAll('a[href]')).map(a => a.getAttribute('href'))"
        )
        queue: deque[tuple[str, int]] = deque()
        seen_links: set[str] = set()
        for href in raw_hrefs or []:
            if not isinstance(href, str) or not _is_checkable_link(href):
                continue
            absolute = urljoin(final_url, href)
            if absolute in seen_links:
                continue
            if same_origin_only and f"{urlparse(absolute).scheme}://{urlparse(absolute).netloc}".lower() != target_origin:
                # Still SSRF-validate external links but do not crawl further.
                ext_ok, ext_err, _ = url_validator(absolute)
                if not ext_ok:
                    broken_links.append(
                        {"url": absolute, "status": None, "reason": f"Blocked: {ext_err}"}
                    )
                continue
            seen_links.add(absolute)
            queue.append((absolute, 1))
            if len(seen_links) >= max(1, min(max_pages, _MAX_BROKEN_LINKS_CHECK)):
                break

        while queue and links_checked < max(1, min(max_pages, _MAX_BROKEN_LINKS_CHECK)):
            link, depth = queue.popleft()
            if depth > max(1, crawl_depth):
                continue
            link_ok, link_err, _ = url_validator(link)
            if not link_ok:
                broken_links.append(
                    {"url": link, "status": None, "reason": f"Blocked: {link_err}"}
                )
                continue
            links_checked += 1
            if link_prober is not None:
                probe = await link_prober(link)
                code = probe.get("status_code")
                if not probe.get("reachable") or (isinstance(code, int) and code >= 400):
                    broken_links.append(
                        {
                            "url": link,
                            "status": code,
                            "reason": probe.get("error") or f"HTTP {code}",
                        }
                    )

    screenshot_result: dict[str, Any] = {"captured": False}
    if screenshot_file is not None:
        await page.screenshot(path=str(screenshot_file), full_page=True, timeout=timeout_ms)
        screenshot_result = {
            "captured": True,
            "path": str(screenshot_file),
            "sha256": hashlib.sha256(screenshot_file.read_bytes()).hexdigest()
            if screenshot_file.is_file()
            else None,
        }
        if baseline_screenshot is not None:
            screenshot_result["visual_regression"] = compare_screenshots(
                baseline_screenshot,
                screenshot_file,
                allowed_dir=screenshot_dir,
                diff_output_name=diff_output_name,
            )

    return {
        "executed": True,
        "status": EvidenceStatus.RUNTIME_VERIFIED.value,
        "isolation_level": "browser_context",
        "isolation_note": "Browser contexts isolate sessions but do not replace container/egress firewall isolation.",
        "target_url": target_url,
        "final_url": final_url,
        "status_code": status_code,
        "load_duration_ms": load_duration_ms,
        "title": title,
        "auth_flow": auth_result,
        "console_errors": console_errors,
        "js_errors": js_errors,
        "ui_errors": ui_errors,
        "failed_requests": failed_requests,
        "blocked_requests": blocked_requests,
        "pages_crawled": pages_crawled,
        "links_checked": links_checked,
        "broken_links": broken_links,
        "screenshot": screenshot_result,
    }


async def run_browser_checks(
    target_url: str,
    *,
    timeout_seconds: int = 20,
    check_links: bool = True,
    crawl_depth: int = 1,
    max_pages: int = _MAX_BROKEN_LINKS_CHECK,
    same_origin_only: bool = True,
    viewport: str = "desktop",
    auth_config: dict[str, Any] | None = None,
    screenshot_name: str | None = None,
    baseline_screenshot: str | None = None,
    diff_output_name: str | None = None,
    screenshot_dir: Path | str | None = None,
    playwright_factory: Callable[[], Any] | None = None,
    url_validator: Callable[[str], tuple[bool, str | None, list[str]]] | None = None,
    link_prober: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """Execute isolated browser checks against a validated public URL with guaranteed cleanup.

    Credentials inside ``auth_config`` are used strictly in memory during the run and are
    never logged or echoed in the returned report.
    """
    validator = url_validator or (
        lambda u: validate_external_url(u, allow_http=True, resolve_dns=True)
    )
    ok, err, initial_ips = validator(target_url)
    if not ok:
        return {
            "executed": False,
            "status": EvidenceStatus.BLOCKED.value,
            "target_url": target_url,
            "error": err,
        }

    auth_ok, auth_err = _validate_auth_config(auth_config)
    if not auth_ok:
        return {
            "executed": False,
            "status": EvidenceStatus.BLOCKED.value,
            "target_url": target_url,
            "error": auth_err,
        }

    # URL checks and Playwright request interception cannot constrain Chromium's
    # actual DNS resolution or every network transport. Do not launch a real
    # browser until an independently enforced egress boundary is available.
    if playwright_factory is None:
        return {
            "executed": False,
            "status": EvidenceStatus.BLOCKED.value,
            "target_url": target_url,
            "error": "Browser execution requires an enforced network isolation boundary, which is not configured.",
        }

    screenshot_file, ss_err = _resolve_screenshot_path(screenshot_name, screenshot_dir)
    if ss_err:
        return {
            "executed": False,
            "status": EvidenceStatus.BLOCKED.value,
            "target_url": target_url,
            "error": ss_err,
        }

    baseline_file, base_err = _resolve_screenshot_path(baseline_screenshot, screenshot_dir)
    if base_err:
        return {
            "executed": False,
            "status": EvidenceStatus.BLOCKED.value,
            "target_url": target_url,
            "error": base_err,
        }

    if playwright_factory is None and importlib.util.find_spec("playwright") is None:
        return {
            "executed": False,
            "status": EvidenceStatus.NOT_IMPLEMENTED.value,
            "target_url": target_url,
            "reason": "Playwright Python package is not installed in this environment.",
        }

    bounded_timeout = max(_MIN_TIMEOUT_SECONDS, min(int(timeout_seconds), _MAX_TIMEOUT_SECONDS))
    timeout_ms = bounded_timeout * 1000

    pw_manager = None
    pw = None
    browser = None
    context = None
    page = None

    async def _default_link_probe(url: str) -> dict[str, Any]:
        from devops.health.checker import probe_http_health

        return await probe_http_health(url, max_redirects=0)

    vp = VIEWPORT_PRESETS.get(viewport.lower(), VIEWPORT_PRESETS["desktop"])
    try:
        async with _BROWSER_SEMAPHORE:
            if playwright_factory is not None:
                pw_manager = playwright_factory()
            else:
                from playwright.async_api import async_playwright  # type: ignore[import-not-found]

                pw_manager = async_playwright()

            pw = await pw_manager.__aenter__()
            browser = await pw.chromium.launch(
                headless=True,
                args=[
                    "--disable-gpu",
                    "--disable-dev-shm-usage",
                    "--no-first-run",
                    "--disable-extensions",
                    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                ],
            )
            context = await browser.new_context(
                ignore_https_errors=False,
                java_script_enabled=True,
                accept_downloads=False,
                service_workers="block",
                viewport=vp,
            )
            page = await context.new_page()

            return await asyncio.wait_for(
                _run_with_page(
                    page=page,
                    context=context,
                    target_url=target_url,
                    timeout_ms=timeout_ms,
                    check_links=check_links,
                    crawl_depth=crawl_depth,
                    max_pages=max_pages,
                    same_origin_only=same_origin_only,
                    auth_config=auth_config,
                    screenshot_file=screenshot_file,
                    baseline_screenshot=baseline_file,
                    screenshot_dir=screenshot_dir,
                    diff_output_name=diff_output_name,
                    initial_ips=initial_ips,
                    url_validator=validator,
                    link_prober=link_prober or _default_link_probe,
                ),
                timeout=float(bounded_timeout),
            )
    except TimeoutError:
        return {
            "executed": True,
            "status": EvidenceStatus.BLOCKED.value,
            "target_url": target_url,
            "error": f"Browser automation timed out after {bounded_timeout}s.",
        }
    except Exception as exc:
        return {
            "executed": False,
            "status": EvidenceStatus.BLOCKED.value,
            "target_url": target_url,
            "error": f"{type(exc).__name__}: {exc}",
        }
    finally:
        # Guarantee complete resource cleanup in reverse order.
        for resource in (page, context, browser):
            if resource is not None:
                try:
                    await resource.close()
                except Exception:  # noqa: S110
                    pass
        if pw_manager is not None and pw is not None:
            try:
                await pw_manager.__aexit__(None, None, None)
            except Exception:  # noqa: S110
                pass
