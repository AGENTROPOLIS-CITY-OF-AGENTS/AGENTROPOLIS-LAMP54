#!/usr/bin/env python3
"""Headless browser regression for the LAMP54 static showcase.

Serves the repository on 127.0.0.1 and drives Chrome/Chromium over the
DevTools Protocol using only the Python standard library. Playwright is used
only when it is already installed and no Chrome binary is found.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

VIEWPORTS = (
    ("desktop", 1280, 800, False),
    ("phone", 390, 844, True),
)
PREVIEW_SRCS = [
    "previews/shadow-theatre.png",
    "previews/my-home-gym.png",
    "previews/a-day-with-margaret.png",
    "previews/dj-club.png",
]
ROOM_TITLES = [
    "Shadow Story",
    "Home Gym",
    "A day with Margaret",
    "FILAMENT",
]
def receipt_ok(text: str) -> bool:
    return (text or "").strip() == "LOCAL PREVIEW - NO AUTHORITY"
CHROME_CANDIDATES = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "chrome",
)


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        return


def start_server(root: Path) -> tuple[ThreadingHTTPServer, int]:
    os.chdir(root)
    server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    if host != "127.0.0.1":
        raise RuntimeError(f"server bound unexpected host {host}")
    return server, int(port)


def find_chrome() -> str | None:
    for name in CHROME_CANDIDATES:
        path = shutil.which(name)
        if path:
            return path
    extra = [
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for path in extra:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class WebSocketClient:
    def __init__(self, url: str, timeout: float = 20.0) -> None:
        parsed = urlparse(url)
        if parsed.scheme != "ws":
            raise RuntimeError(f"only ws:// CDP URLs are supported, got {url}")
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 80
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n"
        )
        self.sock.sendall(request.encode("ascii"))
        header = b""
        while b"\r\n\r\n" not in header:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("CDP websocket handshake closed")
            header += chunk
        status_line = header.split(b"\r\n", 1)[0]
        if b"101" not in status_line:
            raise RuntimeError(f"CDP websocket handshake failed: {status_line!r}")
        accept_src = key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        expected = base64.b64encode(hashlib.sha1(accept_src.encode("ascii")).digest())
        if expected not in header:
            raise RuntimeError("CDP websocket accept key mismatch")
        leftover = header.split(b"\r\n\r\n", 1)[1]
        self._buffer = leftover

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    def _recv_exact(self, size: int) -> bytes:
        while len(self._buffer) < size:
            chunk = self.sock.recv(max(4096, size - len(self._buffer)))
            if not chunk:
                raise RuntimeError("CDP websocket closed")
            self._buffer += chunk
        data = self._buffer[:size]
        self._buffer = self._buffer[size:]
        return data

    def send_text(self, text: str) -> None:
        payload = text.encode("utf-8")
        header = bytearray([0x81])
        length = len(payload)
        mask_bit = 0x80
        if length < 126:
            header.append(mask_bit | length)
        elif length < 65536:
            header.append(mask_bit | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(mask_bit | 127)
            header.extend(struct.pack("!Q", length))
        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + masked)

    def recv_text(self) -> str:
        fragments: list[bytes] = []
        while True:
            hdr = self._recv_exact(2)
            fin = hdr[0] & 0x80
            opcode = hdr[0] & 0x0F
            masked = hdr[1] & 0x80
            length = hdr[1] & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else b""
            payload = self._recv_exact(length)
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x8:
                raise RuntimeError("CDP websocket closed by peer")
            if opcode == 0x9:
                self._send_pong(payload)
                continue
            if opcode == 0xA:
                continue
            if opcode in (0x1, 0x2, 0x0):
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8")
                continue
            raise RuntimeError(f"unsupported websocket opcode {opcode}")

    def _send_pong(self, payload: bytes) -> None:
        header = bytearray([0x8A])
        length = len(payload)
        mask_bit = 0x80
        if length < 126:
            header.append(mask_bit | length)
        else:
            header.append(mask_bit | 126)
            header.extend(struct.pack("!H", length))
        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + masked)


class CdpSession:
    def __init__(self, ws: WebSocketClient) -> None:
        self.ws = ws
        self.next_id = 0
        self.events: list[dict[str, Any]] = []
        self.session_id: str | None = None

    def call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 20.0) -> Any:
        self.next_id += 1
        message_id = self.next_id
        payload: dict[str, Any] = {"id": message_id, "method": method, "params": params or {}}
        if self.session_id:
            payload["sessionId"] = self.session_id
        self.ws.send_text(json.dumps(payload))
        deadline = time.time() + timeout
        while time.time() < deadline:
            raw = self.ws.recv_text()
            data = json.loads(raw)
            if data.get("id") == message_id:
                if "error" in data:
                    raise RuntimeError(f"CDP {method} failed: {data['error']}")
                return data.get("result", {})
            self.events.append(data)
        raise TimeoutError(f"CDP {method} timed out")

    def drain(self, seconds: float = 0.2) -> None:
        deadline = time.time() + seconds
        self.ws.sock.settimeout(0.05)
        try:
            while time.time() < deadline:
                try:
                    raw = self.ws.recv_text()
                except (TimeoutError, socket.timeout):
                    continue
                self.events.append(json.loads(raw))
        finally:
            self.ws.sock.settimeout(20.0)

    def evaluate(self, expression: str) -> Any:
        result = self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
        )
        if result.get("exceptionDetails"):
            raise RuntimeError(f"JS exception: {result['exceptionDetails']}")
        return result.get("result", {}).get("value")


def wait_for_cdp(port: int, timeout: float = 15.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    last_error = None
    url = f"http://127.0.0.1:{port}/json/version"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc
            time.sleep(0.1)
    raise RuntimeError(f"Chrome CDP did not become ready: {last_error}")


def launch_chrome(binary: str, port: int, user_data: str) -> subprocess.Popen[str]:
    cmd = [
        binary,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-background-networking",
        "--disable-sync",
        "--disable-component-update",
        "--disable-default-apps",
        "--no-first-run",
        "--no-default-browser-check",
        "--metrics-recording-only",
        "--mute-audio",
        f"--remote-debugging-port={port}",
        f"--user-data-dir={user_data}",
        "about:blank",
    ]
    return subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )


def is_local_url(url: str, port: int) -> bool:
    if url.startswith(("data:", "blob:", "about:", "chrome:", "chrome-extension:", "devtools:")):
        return True
    parsed = urlparse(url)
    if parsed.scheme in {"http", "https"}:
        host = parsed.hostname or ""
        return host in {"127.0.0.1", "localhost"} and (parsed.port in {port, None} or parsed.port == port)
    return False


def collect_network_issues(events: list[dict[str, Any]], page_port: int) -> tuple[list[str], list[str]]:
    failed: list[str] = []
    external: list[str] = []
    request_urls: dict[str, str] = {}
    for event in events:
        method = event.get("method")
        params = event.get("params") or {}
        if method == "Network.requestWillBeSent":
            url = (params.get("request") or {}).get("url") or ""
            request_id = params.get("requestId") or ""
            request_urls[request_id] = url
            if url.endswith("/favicon.ico"):
                continue
            if not is_local_url(url, page_port):
                external.append(url)
        elif method == "Network.loadingFailed":
            request_id = params.get("requestId") or ""
            url = request_urls.get(request_id, "")
            if url.endswith("/favicon.ico"):
                continue
            if params.get("canceled"):
                continue
            failed.append(f"{url or request_id}: {params.get('errorText')}")
        elif method == "Network.responseReceived":
            response = params.get("response") or {}
            url = response.get("url") or ""
            status = int(response.get("status") or 0)
            if url.endswith("/favicon.ico"):
                continue
            if is_local_url(url, page_port) and status >= 400:
                failed.append(f"{url} HTTP {status}")
    return failed, external


def collect_console_issues(events: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    console_errors: list[str] = []
    page_errors: list[str] = []
    for event in events:
        method = event.get("method")
        params = event.get("params") or {}
        if method == "Runtime.consoleAPICalled" and params.get("type") == "error":
            args = params.get("args") or []
            text = " ".join(str(arg.get("value", arg.get("description", ""))) for arg in args)
            console_errors.append(text or "console.error")
        elif method == "Runtime.exceptionThrown":
            details = params.get("exceptionDetails") or {}
            page_errors.append(details.get("text") or json.dumps(details))
        elif method == "Log.entryAdded":
            entry = params.get("entry") or {}
            if entry.get("level") == "error":
                url = entry.get("url") or ""
                if url.endswith("/favicon.ico"):
                    continue
                console_errors.append(entry.get("text") or "log error")
    return console_errors, page_errors


PAGE_STATE_JS = """
(() => {
  const gate = document.getElementById('gate');
  const app = document.getElementById('app');
  const receipt = document.getElementById('receipt');
  const gateStyle = gate ? getComputedStyle(gate) : null;
  const appHidden = !app ? true : (app.hidden || getComputedStyle(app).display === 'none');
  const gateVisible = !!(gate && gateStyle && gateStyle.display !== 'none' && gateStyle.visibility !== 'hidden' && gate.getClientRects().length);
  return {
    gateVisible,
    appHidden,
    receipt: receipt ? receipt.textContent : '',
    cards: [...document.querySelectorAll('#rooms .card h3')].map(n => n.textContent),
    images: [...document.querySelectorAll('#rooms img')].map(img => ({
      src: img.getAttribute('src'),
      complete: img.complete,
      naturalWidth: img.naturalWidth
    }))
  };
})()
"""


FALLBACK_STATE_JS = """
(() => {
  const c = document.getElementById('c');
  const stage = document.getElementById('stage');
  const button = document.getElementById('fallbackBtn');
  const controls = [...document.querySelectorAll('[data-view]')];
  return {canvasHidden: c.hidden || getComputedStyle(c).display === 'none',
    stageHidden: stage.hidden || getComputedStyle(stage).display === 'none',
    pressed: button.getAttribute('aria-pressed'), disabled: button.disabled,
    viewDisabled: controls.map(b => b.disabled),
    status: document.getElementById('gl-status').textContent,
    cards: document.querySelectorAll('#rooms .card').length};
})()
"""

def fallback_errors(state, hidden, unavailable):
    problems = []
    if state.get("canvasHidden") is not hidden or state.get("stageHidden") is not hidden:
        problems.append("canvas/stage visibility mismatch")
    if state.get("pressed") != ("true" if hidden else "false"):
        problems.append("aria-pressed mismatch")
    if state.get("disabled") is not unavailable:
        problems.append("fallback availability mismatch")
    if state.get("viewDisabled") != [hidden, hidden]:
        problems.append("orbit controls state mismatch")
    status = state.get("status", "")
    expected = ("WebGL unavailable." if unavailable else
                "Cards-only fallback on." if hidden else "WebGL tower active.")
    if not status.startswith(expected):
        problems.append("status mismatch")
    if state.get("cards") != 4:
        problems.append("room cards missing")
    return problems


def check_fallback(evaluate, name):
    failures = []
    state = evaluate(FALLBACK_STATE_JS)
    unavailable = state.get("disabled") is True
    phases = [("entry", state, unavailable, unavailable)]
    if not unavailable:
        for selector in ("[data-view='front']", "[data-view='orbit']"):
            evaluate("document.querySelector(" + repr(selector) + ").click()")
        evaluate("document.getElementById('fallbackBtn').click()")
        phases.append(("cards-only", evaluate(FALLBACK_STATE_JS), True, False))
        evaluate("document.getElementById('fallbackBtn').click()")
        phases.append(("restored", evaluate(FALLBACK_STATE_JS), False, False))
    for phase, snapshot, hidden, unavailable in phases:
        found = fallback_errors(snapshot, hidden, unavailable)
        if found:
            failures.extend(f"{name}: {phase}: {error}" for error in found)
            print(f"FAIL {name}: {phase} {found}")
        else:
            print(f"OK   {name}: {phase} visibility, ARIA, status and controls")
    return failures


def run_viewport(session: CdpSession, page_url: str, page_port: int, name: str, width: int, height: int, mobile: bool) -> list[str]:
    failures: list[str] = []
    print(f"\n== viewport {name} {width}x{height} ==")
    session.events.clear()
    session.call(
        "Emulation.setDeviceMetricsOverride",
        {
            "width": width,
            "height": height,
            "deviceScaleFactor": 1,
            "mobile": mobile,
        },
    )
    session.call("Page.navigate", {"url": page_url})
    deadline = time.time() + 15
    loaded = False
    while time.time() < deadline:
        session.drain(0.2)
        if any(event.get("method") == "Page.loadEventFired" for event in session.events):
            loaded = True
            break
    if not loaded:
        failures.append(f"{name}: page load timeout")
        print(f"FAIL {name}: page load timeout")
        return failures
    session.drain(0.3)

    state = session.evaluate(PAGE_STATE_JS)
    if not state.get("gateVisible"):
        failures.append(f"{name}: ENTITY54 gate not visible")
        print(f"FAIL {name}: ENTITY54 gate not visible")
    else:
        print(f"OK   {name}: ENTITY54 gate visible")
    if not state.get("appHidden"):
        failures.append(f"{name}: #app was visible before PRESENT SLIP")
        print(f"FAIL {name}: #app was visible before PRESENT SLIP")
    else:
        print(f"OK   {name}: #app hidden before gate")

    session.evaluate("document.getElementById('enter').click()")
    session.drain(0.4)
    state = session.evaluate(PAGE_STATE_JS)
    receipt = state.get("receipt") or ""
    if not receipt_ok(receipt):
        failures.append(f"{name}: receipt text missing after PRESENT SLIP ({receipt!r})")
        print(f"FAIL {name}: receipt text missing ({receipt!r})")
    else:
        print(f"OK   {name}: receipt text appeared")
    if state.get("appHidden"):
        failures.append(f"{name}: #app stayed hidden after PRESENT SLIP")
        print(f"FAIL {name}: #app stayed hidden after PRESENT SLIP")
    else:
        print(f"OK   {name}: #app visible after PRESENT SLIP")

    session.evaluate(
        """
        (() => {
          document.querySelectorAll('#rooms img').forEach(img => {
            img.loading = 'eager';
            img.scrollIntoView({block: 'center'});
          });
        })()
        """
    )
    images_ok = False
    image_state: list[dict[str, Any]] = []
    for _ in range(40):
        session.drain(0.15)
        image_state = session.evaluate(
            """
            [...document.querySelectorAll('#rooms img')].map(img => ({
              src: img.getAttribute('src'),
              complete: img.complete,
              naturalWidth: img.naturalWidth
            }))
            """
        )
        if (
            len(image_state) == 4
            and all(item.get("complete") and int(item.get("naturalWidth") or 0) > 0 for item in image_state)
        ):
            images_ok = True
            break
    state = session.evaluate(PAGE_STATE_JS)
    cards = state.get("cards") or []
    if cards != ROOM_TITLES:
        failures.append(f"{name}: room cards mismatch {cards}")
        print(f"FAIL {name}: room cards mismatch {cards}")
    else:
        print(f"OK   {name}: all 4 room cards present")
    srcs = [item.get("src") for item in image_state]
    if srcs != PREVIEW_SRCS or not images_ok:
        failures.append(f"{name}: preview images failed to load {image_state}")
        print(f"FAIL {name}: preview images failed to load {image_state}")
    else:
        print(f"OK   {name}: all 4 preview images loaded")

    failures.extend(check_fallback(session.evaluate, name))

    session.drain(0.4)
    console_errors, page_errors = collect_console_issues(session.events)
    failed_local, external = collect_network_issues(session.events, page_port)
    if console_errors:
        failures.append(f"{name}: console errors {console_errors}")
        print(f"FAIL {name}: console errors {console_errors}")
    else:
        print(f"OK   {name}: zero console errors")
    if page_errors:
        failures.append(f"{name}: uncaught page errors {page_errors}")
        print(f"FAIL {name}: uncaught page errors {page_errors}")
    else:
        print(f"OK   {name}: zero uncaught page errors")
    if failed_local:
        failures.append(f"{name}: failed local requests {failed_local}")
        print(f"FAIL {name}: failed local requests {failed_local}")
    else:
        print(f"OK   {name}: zero failed local requests")
    if external:
        failures.append(f"{name}: external network requests {external}")
        print(f"FAIL {name}: external network requests {external}")
    else:
        print(f"OK   {name}: zero external network requests")
    return failures


def run_cdp(chrome: str, page_url: str, page_port: int) -> list[str]:
    debug_port = free_port()
    user_data = tempfile.mkdtemp(prefix="lamp54-chrome-")
    proc = launch_chrome(chrome, debug_port, user_data)
    ws = None
    failures: list[str] = []
    try:
        version = wait_for_cdp(debug_port)
        ws_url = version.get("webSocketDebuggerUrl")
        if not ws_url:
            raise RuntimeError("Chrome did not expose webSocketDebuggerUrl")
        print(f"chrome: {chrome}")
        print(f"cdp: {version.get('Browser')}")
        ws = WebSocketClient(ws_url)
        session = CdpSession(ws)
        target = session.call("Target.createTarget", {"url": "about:blank"})
        attached = session.call(
            "Target.attachToTarget",
            {"targetId": target["targetId"], "flatten": True},
        )
        session.session_id = attached["sessionId"]
        session.call("Page.enable")
        session.call("Runtime.enable")
        session.call("Network.enable")
        session.call("Log.enable")
        for name, width, height, mobile in VIEWPORTS:
            failures.extend(run_viewport(session, page_url, page_port, name, width, height, mobile))
        return failures
    finally:
        if ws is not None:
            ws.close()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(user_data, ignore_errors=True)


def run_playwright(page_url: str) -> list[str]:
    from playwright.sync_api import sync_playwright  # type: ignore

    failures: list[str] = []
    print("driver: playwright")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            for name, width, height, mobile in VIEWPORTS:
                print(f"\n== viewport {name} {width}x{height} ==")
                context = browser.new_context(
                    viewport={"width": width, "height": height},
                    is_mobile=mobile,
                )
                page = context.new_page()
                console_errors: list[str] = []
                page_errors: list[str] = []
                failed_local: list[str] = []
                external: list[str] = []

                def on_console(msg: Any) -> None:
                    if msg.type == "error":
                        console_errors.append(msg.text)

                def on_page_error(exc: Any) -> None:
                    page_errors.append(str(exc))

                def on_request_failed(request: Any) -> None:
                    url = request.url
                    if url.endswith("/favicon.ico"):
                        return
                    failed_local.append(url)

                def on_request(request: Any) -> None:
                    url = request.url
                    parsed = urlparse(url)
                    if parsed.scheme in {"http", "https"} and parsed.hostname not in {"127.0.0.1", "localhost"}:
                        external.append(url)

                def on_response(response: Any) -> None:
                    url = response.url
                    if url.endswith("/favicon.ico"):
                        return
                    parsed = urlparse(url)
                    if parsed.hostname in {"127.0.0.1", "localhost"} and response.status >= 400:
                        failed_local.append(f"{url} HTTP {response.status}")

                page.on("console", on_console)
                page.on("pageerror", on_page_error)
                page.on("requestfailed", on_request_failed)
                page.on("request", on_request)
                page.on("response", on_response)
                page.goto(page_url, wait_until="load")
                gate_visible = page.locator("#gate").is_visible()
                app_hidden = page.locator("#app").is_hidden()
                if not gate_visible:
                    failures.append(f"{name}: ENTITY54 gate not visible")
                else:
                    print(f"OK   {name}: ENTITY54 gate visible")
                if not app_hidden:
                    failures.append(f"{name}: #app was visible before PRESENT SLIP")
                else:
                    print(f"OK   {name}: #app hidden before gate")
                page.locator("#enter").click()
                receipt = page.locator("#receipt").inner_text()
                if not receipt_ok(receipt):
                    failures.append(f"{name}: receipt text missing")
                else:
                    print(f"OK   {name}: receipt text appeared")
                if page.locator("#app").is_hidden():
                    failures.append(f"{name}: #app stayed hidden")
                else:
                    print(f"OK   {name}: #app visible after PRESENT SLIP")
                titles = page.locator("#rooms .card h3").all_inner_texts()
                if titles != ROOM_TITLES:
                    failures.append(f"{name}: room cards mismatch {titles}")
                else:
                    print(f"OK   {name}: all 4 room cards present")
                images = page.locator("#rooms img")
                count = images.count()
                loaded = True
                if count != 4:
                    loaded = False
                for index in range(count):
                    img = images.nth(index)
                    img.scroll_into_view_if_needed()
                    handle = img.element_handle()
                    if handle is None:
                        loaded = False
                        continue
                    page.wait_for_function(
                        "(el) => el.complete && el.naturalWidth > 0",
                        arg=handle,
                        timeout=10000,
                    )
                if not loaded:
                    failures.append(f"{name}: preview images failed to load")
                else:
                    print(f"OK   {name}: all 4 preview images loaded")
                failures.extend(check_fallback(page.evaluate, name))
                if console_errors:
                    failures.append(f"{name}: console errors {console_errors}")
                else:
                    print(f"OK   {name}: zero console errors")
                if page_errors:
                    failures.append(f"{name}: uncaught page errors {page_errors}")
                else:
                    print(f"OK   {name}: zero uncaught page errors")
                if failed_local:
                    failures.append(f"{name}: failed local requests {failed_local}")
                else:
                    print(f"OK   {name}: zero failed local requests")
                if external:
                    failures.append(f"{name}: external network requests {external}")
                else:
                    print(f"OK   {name}: zero external network requests")
                context.close()
        finally:
            browser.close()
    return failures


def main() -> int:
    root = repo_root()
    print("LAMP54 browser regression")
    print(f"repo: {root}")
    server, port = start_server(root)
    page_url = f"http://127.0.0.1:{port}/index.html"
    print(f"serving: {page_url}")
    failures: list[str] = []
    try:
        chrome = find_chrome()
        if chrome:
            print("driver: chrome-cdp")
            failures = run_cdp(chrome, page_url, port)
        else:
            try:
                import playwright  # noqa: F401
            except ImportError:
                print("FAIL: no Chrome/Chromium binary and Playwright is not installed")
                return 1
            failures = run_playwright(page_url)
    except Exception as exc:  # fail-closed
        print(f"FAIL: browser regression error: {exc}")
        return 1
    finally:
        server.shutdown()
        server.server_close()

    print("\n== summary ==")
    print(f"viewports: {len(VIEWPORTS)}")
    print(f"failures: {len(failures)}")
    if failures:
        print("RESULT FAIL")
        for item in failures:
            print(f"  - {item}")
        return 1
    print("RESULT PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
