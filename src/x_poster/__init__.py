from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from camoufox.sync_api import Camoufox
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

APP_DIR = Path(__file__).resolve().parents[2]
PROFILE_DIR = APP_DIR / ".camoufox-profile"
DEBUG_DIR = APP_DIR / ".x-poster-debug"
COOKIE_META_FILE = "cookie-source.json"
EXCLUDED_COOKIE_NAMES = {"__cf_bm"}
HOME_URL = "https://x.com/home"
LOGIN_URL = "https://x.com/i/flow/login"
COMPOSE_URL = "https://x.com/compose/post"
TEXTBOX_SELECTORS = (
    "[data-testid='tweetTextarea_0']",
    "div[data-testid='tweetTextarea_0'][role='textbox']",
    "div[role='textbox'][contenteditable='true']",
)
POST_BUTTON_SELECTORS = (
    "[data-testid='tweetButtonInline']",
    "[data-testid='tweetButton']",
)
POST_SENT_TOAST_SELECTOR = "[data-testid='toast']:has-text('Your post was sent.')"
POST_SENT_VIEW_SELECTOR = f"{POST_SENT_TOAST_SELECTOR} a[href*='/status/']"
POST_ERROR_TOAST_SELECTOR = "[data-testid='toast']:has-text('Something went wrong')"
LOGGED_IN_SELECTORS = (
    "[data-testid='SideNav_AccountSwitcher_Button']",
    "[data-testid='AppTabBar_Home_Link']",
    "[data-testid='tweetTextarea_0']",
)
CHALLENGE_SELECTORS = (
    "text=/suspicious activity/i",
    "text=/unusual login activity/i",
    "text=/verify/i",
    "text=/confirm your identity/i",
    "text=/temporarily restricted/i",
    "[data-testid='toast']",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="x-poster",
        description="CLI poster for X/Twitter using Camoufox.",
    )
    parser.add_argument(
        "--profile-dir",
        default=str(PROFILE_DIR),
        help=f"Persistent Camoufox profile directory. Default: {PROFILE_DIR}",
    )
    parser.add_argument(
        "--locale",
        default="en-US",
        help="Locale passed to Camoufox. Default: en-US",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run Camoufox in headless mode where possible.",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser(
        "login",
        help="Open X login in a visible browser and persist the session.",
    )
    subparsers.add_parser(
        "status",
        help="Check whether the saved session still appears logged in.",
    )
    subparsers.add_parser(
        "warmup",
        help="Open X home visibly so you can complete normal checks manually.",
    )

    import_parser = subparsers.add_parser(
        "import-cookies",
        help="Import exported X/Twitter cookies into the Camoufox profile.",
    )
    import_parser.add_argument(
        "cookie_file",
        type=Path,
        help="Cookie export file in Netscape or JSON format.",
    )

    post_parser = subparsers.add_parser("post", help="Create a post on X.")
    post_parser.add_argument("text", help="Post text.")
    post_parser.add_argument(
        "--wait-after",
        type=float,
        default=10.0,
        help="Seconds to keep the browser open after submitting. Default: 10.",
    )

    subparsers.add_parser(
        "logout",
        help="Delete the saved Camoufox profile directory.",
    )
    return parser


def open_context(profile_dir: Path, *, headless: bool, locale: str):
    profile_dir.mkdir(parents=True, exist_ok=True)
    return Camoufox(
        persistent_context=True,
        user_data_dir=str(profile_dir),
        headless=headless,
        humanize=True,
        locale=locale,
        block_webrtc=True,
    )


def first_visible_locator(page, selectors: tuple[str, ...], timeout: int = 15_000):
    last_error: Exception | None = None
    for selector in selectors:
        locator = page.locator(selector).first
        try:
            locator.wait_for(state="visible", timeout=timeout)
            return locator
        except PlaywrightTimeoutError as exc:
            last_error = exc
    raise RuntimeError(
        f"Could not find any visible locator from selectors: {selectors}"
    ) from last_error


def first_enabled_locator(page, selectors: tuple[str, ...], timeout: int = 15_000):
    last_error: Exception | None = None
    for selector in selectors:
        locator = page.locator(selector).first
        try:
            locator.wait_for(state="visible", timeout=timeout)
            page.wait_for_function(
                """element => !element.disabled && element.getAttribute('aria-disabled') !== 'true'""",
                arg=locator.element_handle(),
                timeout=timeout,
            )
            return locator
        except PlaywrightTimeoutError as exc:
            last_error = exc
    raise RuntimeError(
        "Post button stayed disabled. X did not accept the compose text, "
        "or the account cannot post from this session yet."
    ) from last_error


def describe_visible_challenges(page) -> list[str]:
    messages: list[str] = []
    for selector in CHALLENGE_SELECTORS:
        locator = page.locator(selector).first
        try:
            locator.wait_for(state="visible", timeout=500)
            text = locator.inner_text(timeout=1_000).strip()
            if text:
                messages.append(text)
        except PlaywrightTimeoutError:
            continue
    return messages


def save_debug_artifacts(page, label: str) -> Path:
    DEBUG_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = DEBUG_DIR / f"{stamp}-{label}"
    page.screenshot(path=str(base.with_suffix(".png")), full_page=True)
    base.with_suffix(".html").write_text(page.content(), encoding="utf-8")
    return base


def fill_compose_text(page, textbox, text: str) -> None:
    textbox.click()
    select_all = "Meta+A" if sys.platform == "darwin" else "Control+A"
    page.keyboard.press(select_all)
    page.keyboard.press("Backspace")
    page.keyboard.type(text, delay=12)
    page.wait_for_function(
        """([element, expected]) => (element.innerText || element.textContent || '').includes(expected)""",
        arg=[textbox.element_handle(), text],
        timeout=10_000,
    )


def open_sent_post(page) -> str | None:
    try:
        toast = page.locator(POST_SENT_TOAST_SELECTOR).first
        toast.wait_for(state="visible", timeout=20_000)
        view_link = page.locator(POST_SENT_VIEW_SELECTOR).first
        view_link.wait_for(state="visible", timeout=5_000)
        href = view_link.get_attribute("href")
        if not href:
            return None
        status_url = href if href.startswith("http") else f"https://x.com{href}"
        page.goto(status_url, wait_until="domcontentloaded")
        return status_url
    except PlaywrightTimeoutError:
        return None


def toast_text(page, selector: str, timeout: int = 2_000) -> str | None:
    locator = page.locator(selector).first
    try:
        locator.wait_for(state="visible", timeout=timeout)
        return locator.inner_text(timeout=1_000).strip()
    except PlaywrightTimeoutError:
        return None


def submit_post(page, post_button, retries: int) -> str | None:
    attempts = max(0, retries) + 1
    last_error: str | None = None
    for attempt in range(1, attempts + 1):
        post_button.click()
        status_url = open_sent_post(page)
        if status_url:
            return status_url

        last_error = toast_text(page, POST_ERROR_TOAST_SELECTOR)
        if attempt < attempts:
            page.wait_for_timeout(2_500)

    if last_error:
        raise RuntimeError(f"X rejected the post: {last_error}")
    raise RuntimeError("X did not show a success toast after clicking Post.")


def looks_logged_in(page) -> bool:
    for selector in LOGGED_IN_SELECTORS:
        try:
            page.locator(selector).first.wait_for(state="visible", timeout=4_000)
            return True
        except PlaywrightTimeoutError:
            continue
    return False


def ensure_logged_in(page) -> None:
    page.goto(HOME_URL, wait_until="domcontentloaded")
    if not looks_logged_in(page):
        raise RuntimeError(
            "No active X session found. Run `uv run x-poster login` first."
        )


def read_post_text(args: argparse.Namespace) -> str:
    text = args.text.strip()
    if not text:
        raise SystemExit("Post text is required.")
    if len(text) > 280:
        raise SystemExit(
            f"Post text is {len(text)} characters. Keep it at 280 or fewer."
        )
    return text


def normalize_cookie_domain(domain: str) -> str:
    return domain.strip().lstrip(".").lower()


def is_x_cookie(cookie: dict[str, Any]) -> bool:
    domain = normalize_cookie_domain(str(cookie.get("domain", "")))
    return (
        domain == "x.com"
        or domain.endswith(".x.com")
        or domain == "twitter.com"
        or domain.endswith(".twitter.com")
    )


def should_import_cookie(cookie: dict[str, Any]) -> bool:
    name = str(cookie.get("name", "")).lower()
    return is_x_cookie(cookie) and name not in EXCLUDED_COOKIE_NAMES


def same_site_value(value: Any) -> str | None:
    if not value:
        return None
    normalized = str(value).strip().lower()
    mapping = {
        "strict": "Strict",
        "lax": "Lax",
        "none": "None",
        "no_restriction": "None",
        "unspecified": None,
    }
    return mapping.get(normalized)


def parse_netscape_cookies(path: Path) -> list[dict[str, Any]]:
    cookies: list[dict[str, Any]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or (line.startswith("#") and not line.startswith("#HttpOnly_")):
            continue
        http_only = line.startswith("#HttpOnly_")
        if http_only:
            line = line.removeprefix("#HttpOnly_")
        parts = line.split("\t")
        if len(parts) != 7:
            continue
        domain, _include_subdomains, path_value, secure, expires, name, value = parts
        cookie: dict[str, Any] = {
            "name": name,
            "value": value,
            "domain": domain,
            "path": path_value or "/",
            "secure": secure.upper() == "TRUE",
            "httpOnly": http_only,
        }
        try:
            expires_float = float(expires)
            if expires_float > 0:
                cookie["expires"] = expires_float
        except ValueError:
            pass
        cookies.append(cookie)
    return cookies


def parse_json_cookies(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("cookies", [])
    if not isinstance(data, list):
        raise RuntimeError("JSON cookie file must be a list or contain a cookies list.")

    cookies: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        value = item.get("value")
        domain = item.get("domain")
        if not name or value is None or not domain:
            continue
        cookie: dict[str, Any] = {
            "name": str(name),
            "value": str(value),
            "domain": str(domain),
            "path": str(item.get("path") or "/"),
            "secure": bool(item.get("secure", True)),
            "httpOnly": bool(item.get("httpOnly", item.get("http_only", False))),
        }
        expires = item.get("expires", item.get("expirationDate", item.get("expiry")))
        if expires is not None:
            try:
                expires_float = float(expires)
                if expires_float > 0:
                    cookie["expires"] = expires_float
            except (TypeError, ValueError):
                pass
        same_site = same_site_value(item.get("sameSite", item.get("same_site")))
        if same_site:
            cookie["sameSite"] = same_site
        cookies.append(cookie)
    return cookies


def parse_cookie_file(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise RuntimeError(f"Cookie file does not exist: {path}")
    prefix = path.read_text(encoding="utf-8", errors="ignore").lstrip()[:1]
    if prefix in ("[", "{"):
        return parse_json_cookies(path)
    return parse_netscape_cookies(path)


def cookie_meta_path(profile_dir: Path) -> Path:
    return profile_dir / COOKIE_META_FILE


def save_cookie_source(profile_dir: Path, cookie_file: Path) -> None:
    cookie_meta_path(profile_dir).write_text(
        json.dumps({"cookie_file": str(cookie_file.resolve())}, indent=2),
        encoding="utf-8",
    )


def load_cookie_source(profile_dir: Path) -> Path | None:
    meta_path = cookie_meta_path(profile_dir)
    if not meta_path.exists():
        return None
    try:
        payload = json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    cookie_file = payload.get("cookie_file")
    if not cookie_file:
        return None
    return Path(cookie_file)


def import_cookies_into_profile(
    profile_dir: Path,
    cookie_file: Path,
    *,
    headless: bool,
    locale: str,
    remember_source: bool,
) -> tuple[int, str]:
    imported_cookies = [
        cookie for cookie in parse_cookie_file(cookie_file) if should_import_cookie(cookie)
    ]
    if not imported_cookies:
        raise RuntimeError("No x.com or twitter.com cookies found in the export.")

    with open_context(profile_dir, headless=headless, locale=locale) as context:
        context.add_cookies(imported_cookies)
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(HOME_URL, wait_until="domcontentloaded")
        status = "logged-in" if looks_logged_in(page) else "imported-but-not-verified"
    if remember_source:
        save_cookie_source(profile_dir, cookie_file)
    return len(imported_cookies), status


def run_import_cookies(args: argparse.Namespace) -> int:
    profile_dir = Path(args.profile_dir)
    count, status = import_cookies_into_profile(
        profile_dir,
        args.cookie_file,
        headless=args.headless,
        locale=args.locale,
        remember_source=True,
    )

    print(f"Imported {count} X/Twitter cookies into {profile_dir}")
    print(status)
    return 0 if status == "logged-in" else 1


def run_login(args: argparse.Namespace) -> int:
    if args.headless:
        raise SystemExit("`login` requires a visible browser. Omit --headless.")

    profile_dir = Path(args.profile_dir)
    with open_context(profile_dir, headless=False, locale=args.locale) as context:
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(LOGIN_URL, wait_until="domcontentloaded")
        print("Finish login in the browser window, then press Enter here.", flush=True)
        input()
        page.goto(HOME_URL, wait_until="domcontentloaded")
        if looks_logged_in(page):
            print(f"Session saved to {profile_dir}")
            return 0
        print("Login does not look complete yet. Profile was kept for reuse.")
        return 1


def run_status(args: argparse.Namespace) -> int:
    profile_dir = Path(args.profile_dir)
    with open_context(profile_dir, headless=args.headless, locale=args.locale) as context:
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(HOME_URL, wait_until="domcontentloaded")
        if looks_logged_in(page):
            print("logged-in")
            return 0
        print("logged-out")
        return 1


def run_warmup(args: argparse.Namespace) -> int:
    if args.headless:
        raise SystemExit("`warmup` requires a visible browser. Omit --headless.")

    profile_dir = Path(args.profile_dir)
    with open_context(profile_dir, headless=False, locale=args.locale) as context:
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(HOME_URL, wait_until="domcontentloaded")
        print(
            "Use the browser normally, complete any X checks, then press Enter here.",
            flush=True,
        )
        input()
        page.goto(HOME_URL, wait_until="domcontentloaded")
        if looks_logged_in(page):
            print(f"Session is logged in and saved to {profile_dir}")
            return 0
        print("Session still does not look logged in. Profile was kept for reuse.")
        return 1


def run_post(args: argparse.Namespace) -> int:
    text = read_post_text(args)
    profile_dir = Path(args.profile_dir)
    cookie_file = load_cookie_source(profile_dir)

    if cookie_file:
        count, status = import_cookies_into_profile(
            profile_dir,
            cookie_file,
            headless=args.headless,
            locale=args.locale,
            remember_source=True,
        )
        print(f"Refreshed {count} X/Twitter cookies from {cookie_file}")
        print(status)

    with open_context(profile_dir, headless=args.headless, locale=args.locale) as context:
        page = context.pages[0] if context.pages else context.new_page()
        ensure_logged_in(page)
        page.goto(COMPOSE_URL, wait_until="domcontentloaded")

        try:
            textbox = first_visible_locator(page, TEXTBOX_SELECTORS)
            fill_compose_text(page, textbox, text)
            post_button = first_enabled_locator(page, POST_BUTTON_SELECTORS)
            status_url = submit_post(page, post_button, retries=1)
        except Exception:
            challenges = describe_visible_challenges(page)
            debug_base = save_debug_artifacts(page, "post-failed")
            print(f"debug-screenshot {debug_base.with_suffix('.png')}")
            print(f"debug-html {debug_base.with_suffix('.html')}")
            if challenges:
                print("visible-x-message:")
                for message in challenges:
                    print(message)
            raise

        if args.wait_after > 0:
            page.wait_for_timeout(int(args.wait_after * 1000))

        if status_url:
            print(f"post-submitted {status_url}")
        else:
            print("post-submitted")
        return 0


def run_logout(args: argparse.Namespace) -> int:
    profile_dir = Path(args.profile_dir)
    if profile_dir.exists():
        shutil.rmtree(profile_dir)
        print(f"Removed {profile_dir}")
        return 0
    print(f"Profile directory does not exist: {profile_dir}")
    return 1


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    command_map = {
        "import-cookies": run_import_cookies,
        "login": run_login,
        "status": run_status,
        "warmup": run_warmup,
        "post": run_post,
        "logout": run_logout,
    }
    try:
        raise SystemExit(command_map[args.command](args))
    except KeyboardInterrupt:
        raise SystemExit(130)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
