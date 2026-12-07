"""PC-local ComfyUI launch settings and ownership checks for the environment panel."""
import http.client
import ipaddress
import json
import logging
import os
from pathlib import Path
import threading
import time
from urllib.parse import urlsplit

import project_store

if os.name == "nt":
    import launcher_windows as windows


def endpoint(value):
    if not isinstance(value, str):
        raise ValueError("ComfyUIの接続先を入力してください / Enter the ComfyUI URL")
    value = value.strip()
    u = urlsplit(value if "://" in value else "http://" + value)
    if (u.scheme not in ("http", "https") or u.hostname not in ("127.0.0.1", "localhost", "::1")
            or u.username is not None or u.password is not None or u.path not in ("", "/")
            or u.query or u.fragment or u.port == 0):
        raise ValueError("このPCのComfyUIのURLを指定してください / Use a local ComfyUI URL (localhost, 127.0.0.1 or [::1])")
    port = u.port or (443 if u.scheme == "https" else 80)
    host = "[::1]" if u.hostname == "::1" else u.hostname
    return f"{u.scheme}://{host}:{port}"


def read_api(url, path):
    u = urlsplit(url)
    connection = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
    conn = connection(u.hostname, u.port, timeout=2)
    try:
        conn.connect()
        peer = conn.sock.getpeername()[0]
        if not ipaddress.ip_address(peer).is_loopback:
            raise ValueError("接続先がこのPCではありません / The endpoint is not local")
        conn.request("GET", path)
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"ComfyUI {path}: HTTP {response.status}")
        data = json.loads(response.read(8 * 1024 * 1024 + 1))
        return peer, data
    finally:
        conn.close()


def queue_idle(url, peer):
    try:
        actual, data = read_api(url, "/queue")
        if actual == peer and isinstance(data, dict):
            queues = [data.get(k) for k in ("queue_running", "queue_pending")]
            if all(isinstance(q, list) for q in queues):
                return "comfy_busy" if any(queues) else "idle"
    except (ValueError, OSError, http.client.HTTPException):
        pass
    return "queue_unknown"


def comfy_peer(url):
    peer, stats = read_api(url, "/system_stats")
    if not isinstance(stats, dict) or not isinstance(stats.get("system"), dict) or not isinstance(stats.get("devices"), list):
        raise ValueError("ComfyUIの応答を確認できません / No verified ComfyUI response")
    return peer


def studio_busy(manager):
    return any(ctx.busy() for ctx in [manager.app, *manager.opened.values()])


class Launchers:
    def __init__(self, manager):
        self.manager = manager
        self.lock = threading.RLock()
        self.jobs = {}

    def settings(self):
        with self.manager.guard:
            return dict(self.manager.runtime.get("comfy_launchers", {}))

    def save(self, url, entry):
        with self.manager.guard:
            entries = self.settings()
            if entry is None:
                entries.pop(url, None)
            else:
                entries[url] = entry
            runtime = {**self.manager.runtime, "comfy_launchers": entries}
            project_store.atomic_json(self.manager.runtime_file, runtime)
            self.manager.runtime = runtime

    def register(self, url, filename):
        batch = Path(filename)
        if not batch.is_absolute() or batch.suffix.lower() not in (".bat", ".cmd") or not batch.is_file():
            raise ValueError("起動用の.batまたは.cmdを選んでください / Select an existing .bat or .cmd launcher")
        with self.lock:
            self.save(url, {**self.settings().get(url, {}), "batch": str(batch.resolve())})

    def release(self, url):
        if url in self.jobs:
            windows.close_job(self.jobs.pop(url)[0])

    def close(self):
        with self.lock:
            for url in list(self.jobs):
                self.release(url)

    def observe_start(self, url, attempt):
        # Record the verified listener even when the user closes the panel while
        # models/nodes are loading. A later Studio session can verify that same process.
        until = time.monotonic() + 600
        delay = 1
        while time.monotonic() < until:
            time.sleep(delay)
            delay = min(delay + 1, 5)
            with self.lock:
                if self.jobs.get(url) is not attempt:
                    return
                try:
                    if self.state(url)["state"] not in ("starting", "delayed", "occupied"):
                        return
                except (ValueError, OSError) as exc:
                    logging.warning("ComfyUI launch check for %s: %s", url, exc)
                    return

    def state(self, url):
        with self.lock:
            entry = self.settings().get(url, {})
            job, since = self.jobs.get(url, (None, 0))
            starting = bool(job and windows.active(job))
            if job and not starting:
                self.release(url)
                job = None
            u = urlsplit(url)
            result = {"url": url, "batch": entry.get("batch", ""), "log": entry.get("log", ""),
                      "state": "offline", "queue": ""}
            # Windows can spend several seconds retrying a closed loopback port.
            # A dual-stack IPv6 listener can also accept a client using an IPv4 URL.
            addresses = ["::1"] if u.hostname == "::1" else ["127.0.0.1", "::ffff:127.0.0.1"]
            if u.hostname == "localhost":
                addresses.append("::1")
            if not any(windows.listener_pids(addr, u.port) for addr in addresses):
                if starting:
                    result["state"] = "starting" if time.monotonic() - since < 120 else "delayed"
                elif entry.get("awaiting"):
                    result["state"] = "failed"
                return result
            try:
                peer = comfy_peer(url)
            except (ValueError, OSError, http.client.HTTPException):
                result["state"] = "starting" if starting and time.monotonic()-since < 120 else "occupied"
                return result
            pids = windows.serving_pids(peer, u.port)
            with windows.owned_process(job, pids, entry.get("process", {})) as (process, identity):
                if not process:
                    return {**result, "state": "external"}
                if identity != entry.get("process") or entry.get("awaiting"):
                    self.save(url, {**entry, "process": identity, "awaiting": False})
                check = queue_idle(url, peer)
                if check == "idle":
                    with self.manager.guard:
                        if studio_busy(self.manager):
                            check = "studio_busy"
                return {**result, "state": "owned", "queue": check}

    def start(self, url):
        with self.lock:
            state = self.state(url)
            if state["state"] not in ("offline", "failed"):
                return state
            if not state["batch"]:
                raise ValueError("先に起動バッチを登録してください / Register a launcher first")
            batch = Path(state["batch"])
            if not batch.is_file():
                raise ValueError("起動バッチが見つかりません。登録し直してください / Launcher missing. Register its new location.")
            # Two URL spellings can address the same listener before it binds.
            for other, (job, _) in self.jobs.items():
                if urlsplit(other).port == urlsplit(url).port and windows.active(job):
                    raise ValueError("同じポートの起動バッチが動作中です / A launcher for this port is already running")
            log = self.manager.root / f"comfy-launch-{urlsplit(url).port}.log"
            self.save(url, {"batch": str(batch), "log": str(log), "awaiting": True})
            attempt = (windows.start(batch, log), time.monotonic())
            self.jobs[url] = attempt
            threading.Thread(target=self.observe_start, args=(url, attempt), daemon=True).start()
            return {**state, "state": "starting", "log": str(log)}

    def stop(self, url):
        # A POST already admitted by manager.operation() may still be about to enqueue.
        # Keep new Studio operations behind the same lock until this process is gone.
        with self.lock, self.manager.guard:
            if self.manager.requests > 1 or studio_busy(self.manager):
                raise ValueError("Studioの操作・予約・実行の完了を待ってください / Wait for Studio operations and queued or running jobs")
            entry = self.settings().get(url, {})
            job, _ = self.jobs.get(url, (None, 0))
            if not job and not entry.get("process"):
                raise ValueError("Studioから起動したComfyUIだけ終了できます / Only Studio-started servers can be stopped")
            # Pin the exact listener through the final queue check and termination.
            try:
                peer = comfy_peer(url)
            except (OSError, ValueError, http.client.HTTPException) as exc:
                raise ValueError("ComfyUIの応答を再確認できません / ComfyUI no longer responding") from exc
            port = urlsplit(url).port
            pids = windows.serving_pids(peer, port)
            with windows.owned_process(job, pids, entry.get("process", {}), for_stop=True) as (handle, _):
                if not handle or queue_idle(url, peer) != "idle" or windows.serving_pids(peer, port) != pids:
                    raise ValueError("起動元またはキューの状態が変わりました / Ownership or queue status changed")
                windows.stop(handle)
            self.save(url, {"batch": entry["batch"], "log": entry.get("log", "")})
            self.release(url)
            return self.state(url)
