"""Best-effort generation observations; no model, queue or memory-policy changes."""
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import functools
import hashlib
import json
import logging
import os
from pathlib import Path
import platform
import re
import threading
import time
import urllib.request
import uuid

import diagnostic_host

SESSION = uuid.uuid4().hex
CURRENT = ContextVar("generation_diagnostics", default=None)
LAST = None  # The actual preceding job in this Studio process, including other projects.
INTERVAL = 3.0
STREAM_LIMIT = 64*1024*1024


def websocket_client_available():
    try:
        from websocket import create_connection, WebSocketTimeoutException
    except Exception:
        # A missing or broken optional package must not hide the basic records.
        return False
    return callable(create_connection) and isinstance(WebSocketTimeoutException, type)


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def quiet(fn):
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            logging.warning("Generation diagnostics: %s: %s", fn.__name__, e)
    return wrapped


@quiet
def record(method, *args, **kwargs):
    current = CURRENT.get()
    if current:
        return getattr(current, method)(*args, **kwargs)


@contextmanager
def capture(root, row, family, server, handoff=None):
    """Diagnostics failures must never change the generation outcome."""
    observer = None
    token = None
    try:
        observer = Recorder(root, dict(row), family, server, handoff)
        token = CURRENT.set(observer)
        observer.start()
    except Exception as e:
        logging.warning("Cannot start generation diagnostics: %s", e)
    try:
        yield observer
    finally:
        if observer:
            observer.finish()
        if token is not None:
            CURRENT.reset(token)


class Recorder:
    def __init__(self, root, row, family, server, handoff=None):
        self.started = time.monotonic()
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread = None
        self.closed = False
        self.server = server
        self.path = Path(root)/row["job"]/"diagnostics"/uuid.uuid4().hex
        self.path.mkdir(parents=True)
        self.seen = deque(maxlen=1200)
        self.log_baseline = False
        self.sources = {}
        self.windows = None
        self.prompts = []
        self.last_progress = None
        snap = json.loads(row.get("snapshot") or row.get("snap") or "{}")
        self.summary = {
            "schema": 1, "session": SESSION, "run": self.path.name, "job": row["job"],
            "project": row.get("pid"), "cut": row.get("cut"), "family": family,
            "mode": snap.get("generation_method") or row.get("mode") or row.get("kind") or snap.get("f", {}).get("image_method"),
            "seed": row.get("seed", snap.get("seed")), "edit_seed": row.get("editseed"),
            "created": row.get("created"), "started_at": utc(), "status": "running",
            "server": server, "previous_job": LAST, "handoff": handoff,
            "studio": {"pid": os.getpid(), "python": platform.python_version(), "platform": platform.platform()},
            "snapshot_sha256": digest(snap), "snapshot": snap,
            "sample_interval_seconds": INTERVAL, "sources": {}, "warnings": [],
            "prompts": [], "peaks": {}, "samples": 0,
            "scope": "Comfy stats/logs: whole server; host metrics: Studio PC, all apps/adapters. Node/step times: observed wall time, not GPU profiling.",
        }
        created = row.get("created")
        if isinstance(created, (int,float)) and created > 0:
            seconds = created/1e9 if created > 1e15 else created
            self.summary["queued_ms"] = max(0, round((time.time()-seconds)*1000)-(handoff or {}).get("elapsed_ms",0))
        self.save()

    def stamp(self):
        return {"at": utc(), "elapsed_ms": round((time.monotonic()-self.started)*1000)}

    @quiet
    def save(self):
        with self.lock:
            temp = self.path/"summary.tmp"
            temp.write_text(json.dumps(self.summary, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp, self.path/"summary.json")

    @quiet
    def write(self, name, value):
        with self.lock:
            if self.closed:
                return
            path = self.path/name
            if path.exists() and path.stat().st_size >= STREAM_LIMIT:
                self.warning("File size limit reached: " + name)
                return
            with path.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(json.dumps({**self.stamp(), **value}, ensure_ascii=False) + "\n")

    @quiet
    def event(self, name, **data):
        if name == "upscale_progress":
            if data == self.last_progress:
                return
            self.last_progress = data
        self.write("events.jsonl", {"event": name, **data})

    @quiet
    def warning(self, value):
        with self.lock:
            if value not in self.summary["warnings"]:
                self.summary["warnings"].append(value)

    @quiet
    def outcome(self, status, error=""):
        self.summary.update(status=status, error=error[:3500])

    def request(self, route):
        with urllib.request.urlopen(self.server+route, timeout=1.5) as response:
            data = response.read(4*1024*1024+1)
        if len(data) > 4*1024*1024:
            raise ValueError("Diagnostic response exceeds 4 MiB")
        return json.loads(data)

    def probe(self, key, fn):
        # Do not repeatedly hit missing endpoints/tools during a long render.
        if self.sources.get(key, 0) >= 3:
            return None
        try:
            value = fn()
            self.sources[key] = 0
            self.summary["sources"][key] = "available"
            return value
        except Exception as e:
            self.sources[key] = self.sources.get(key, 0)+1
            self.summary["sources"][key] = "unavailable: " + str(e)[:300]
            return None

    @quiet
    def logs(self):
        def read_logs():
            data = self.request("/internal/logs/raw")
            if not isinstance(data, dict) or not isinstance(data.get("entries"), list) or any(
                not isinstance(e, dict) or not isinstance(e.get("m"), str) for e in data["entries"]):
                raise ValueError("Unsupported Comfy console-log response")
            return data
        data = self.probe("comfy_logs", read_logs)
        if data is None:
            if not self.log_baseline:
                self.warning("Log boundary unavailable; early console lines may be missing")
            return
        entries = data["entries"]
        keys = [digest(x) for x in entries]
        old = set(self.seen)
        if self.log_baseline and len(entries) >= 300 and old and not old.intersection(keys):
            self.warning("Comfy log ring rolled over or server restarted; some lines may be missing")
        for key, entry in zip(keys, entries):
            if self.log_baseline and key not in old:
                self.write("comfy-log.jsonl", {"scope": "server_interval", "entry": entry})
                text = entry.get("m", "")
                if re.search(r"load|offload|unload|freed|reserved|cache|mmap|compiler|storage policy", text, re.I):
                    self.write("memory-actions.jsonl", {"source": "comfy_console", "entry": entry})
            if key not in old:
                self.seen.append(key)
        self.log_baseline = True

    def windows_sample(self):
        if self.windows is None:
            self.windows = diagnostic_host.WindowsMemory()
        return self.windows.sample()

    @quiet
    def sample(self):
        started = time.monotonic()
        sample = {**self.stamp(), "scope": "studio_host", "host_ram": self.probe("host_ram", diagnostic_host.ram),
                  "windows_adapters": self.probe("windows_gpu", self.windows_sample),
                  "nvidia_devices": self.probe("nvidia_smi", diagnostic_host.nvidia)}
        if self.server:
            stats = self.probe("comfy_stats", lambda: self.request("/system_stats"))
            if stats:
                if "comfy_environment" not in self.summary:
                    self.summary["comfy_environment"] = stats.get("system", {})
                sample["comfy"] = {"devices": stats.get("devices"), "system": {k: stats.get("system", {}).get(k) for k in ("ram_total", "ram_free")}}
                devices = stats.get("devices") or []
                if devices:
                    d = devices[0]
                    if isinstance(d.get("vram_total"), (int,float)) and isinstance(d.get("vram_free"), (int,float)):
                        self.peak("comfy_primary_vram_used_bytes", d["vram_total"]-d["vram_free"])
            self.logs()
        for d in (sample["windows_adapters"] or {}).values():
            self.peak("host_max_adapter_shared_bytes", d.get("shared_bytes"))
            self.peak("host_max_adapter_dedicated_bytes", d.get("dedicated_bytes"))
        sample["collection_ms"] = round((time.monotonic()-started)*1000)
        self.write("memory.jsonl", sample)
        self.summary["samples"] += 1
        self.summary["last_sample_at"] = sample["at"]
        self.save()

    def peak(self, name, value):
        if isinstance(value, (int,float)):
            self.summary["peaks"][name] = max(value, self.summary["peaks"].get(name, value))

    @quiet
    def start(self):
        if self.server:
            self.logs()  # Establish the ring boundary before submitting any generation.
        def observe():
            try:
                self.sample()
                while not self.stop.wait(INTERVAL):
                    self.sample()
                self.sample()
            finally:
                if self.windows:
                    self.windows.close()
        self.thread = threading.Thread(target=observe, name="generation-metrics", daemon=True)
        self.thread.start()
        self.event("job_start")

    @quiet
    def before_submit(self, server, payload):
        if server != self.server:
            self.warning("Prompt endpoint differs from monitored server")
        prompt = Prompt(self, len(self.prompts)+1, server, payload)
        self.prompts.append(prompt)
        self.summary["prompts"].append(prompt.info)
        prompt.connect()
        self.save()
        return prompt

    def live_node(self, ticket):
        with self.lock:
            for prompt in reversed(self.prompts):
                if prompt.info.get("prompt_id") == ticket and prompt.live_ticket == ticket and prompt.live:
                    return prompt.live

    @quiet
    def history(self, ticket, value):
        for prompt in self.prompts:
            if prompt.info.get("prompt_id") == ticket and not prompt.info.get("history_saved"):
                (self.path/(prompt.prefix+".history.json")).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
                prompt.info["history_saved"] = True
                prompt.info["history_status"] = value.get("status")
                self.event("history_received", prompt_id=ticket)

    @quiet
    def artifact(self, path, label):
        path = Path(path)
        if not path.is_file():
            return
        # Temporary engine logs can be overwritten each batch; append each completed batch.
        with path.open("rb") as source:
            data = source.read(2*1024*1024)
        self.write("process-logs.jsonl", {"name": label, "text": data.decode("utf-8", "replace"), "truncated": path.stat().st_size > len(data)})

    @quiet
    def finish(self):
        global LAST
        ended = self.stamp()
        self.summary["elapsed_ms"] = ended["elapsed_ms"]
        self.summary["finished_at"] = ended["at"]
        if self.summary["status"] == "running":
            self.summary["status"] = "incomplete"
        self.stop.set()
        for prompt in self.prompts:
            prompt.close()
        if self.thread:
            self.thread.join(9)
            if self.thread.is_alive():
                self.warning("Metrics observer did not stop before finalization")
        self.event("job_end", status=self.summary["status"])
        LAST = {k: self.summary.get(k) for k in ("project","job","family","mode","status","session")}
        with self.lock:
            self.closed = True
            self.save()


class Prompt:
    def __init__(self, owner, index, server, payload):
        self.owner, self.server = owner, server
        self.prefix = f"prompt-{index:02}"
        self.graph = payload["prompt"]
        self.client = payload.get("client_id")
        self.ws, self.thread = None, None
        self.stop = threading.Event()
        self.finished = threading.Event()
        self.node, self.node_started, self.step = None, None, None
        self.live = None
        self.live_ticket = None
        self.sent = time.monotonic()
        self.info = {"index": index, "client_id": self.client, "graph_sha256": digest(self.graph), "nodes": [], "cached": []}
        (owner.path/(self.prefix+".api.json")).write_text(json.dumps(self.graph, ensure_ascii=False, indent=2), encoding="utf-8")
        self.info["models"] = sorted({v for n in self.graph.values() for v in n.get("inputs", {}).values()
            if isinstance(v, str) and v.lower().endswith((".gguf", ".safetensors", ".ckpt", ".bin", ".pt"))})
        fields = {"width","height","length","frames","num_frames","frame_rate","fps","steps","seed","noise_seed","cfg","sampler_name","scheduler","sigmas","denoise"}
        self.info["parameters"] = {key: {"class_type": node["class_type"], **{k:v for k,v in node.get("inputs", {}).items() if k in fields}}
            for key,node in self.graph.items() if fields.intersection(node.get("inputs", {}))}

    @quiet
    def connect(self):
        try:
            import websocket
            from urllib.parse import urlencode
            url = re.sub(r"^http", "ws", self.server) + "/ws?" + urlencode({"clientId": self.client})
            self.ws = websocket.create_connection(url, timeout=1.5, suppress_origin=True, enable_multithread=True)
            self.info["websocket"] = "connected"
        except Exception as e:
            self.info["websocket"] = "unavailable: " + str(e)[:300]
            self.owner.warning("Node/step timings unavailable for " + self.prefix)
            return
        def receive():
            try:
                while not self.stop.is_set():
                    try:
                        message = self.ws.recv()
                    except websocket.WebSocketTimeoutException:
                        continue
                    if not message:
                        break
                    if isinstance(message, str):
                        self.event(json.loads(message))
            except Exception as e:
                if not self.stop.is_set():
                    self.owner.warning("WebSocket observation interrupted: " + str(e)[:200])
            finally:
                with self.owner.lock:
                    self.live = None
                if not self.stop.is_set() and not self.info.get("execution_finished"):
                    self.owner.warning("WebSocket ended before execution completion")
        self.thread = threading.Thread(target=receive, name="comfy-observer", daemon=True)
        self.thread.start()

    @quiet
    def submitted(self, response):
        self.info["prompt_id"] = response.get("prompt_id")
        self.owner.event("submitted", **response)
        self.owner.save()

    @quiet
    def event(self, message):
        kind, data = message.get("type"), message.get("data", {})
        if kind not in ("execution_start","execution_cached","executing","progress","execution_success","execution_error","execution_interrupted"):
            return
        ticket = self.info.get("prompt_id")
        if ticket and data.get("prompt_id") and ticket != data["prompt_id"]:
            return
        with self.owner.lock:
            now = time.monotonic()
            self.owner.write("events.jsonl", {"event": kind, "prompt_index": self.info["index"], "data": data})
            if kind == "execution_start":
                self.info["submit_to_execution_ms"] = round((now-self.sent)*1000)
            elif kind == "execution_cached":
                self.info["cached"] = data.get("nodes", [])
            elif kind == "executing":
                if data.get("node") != self.node or self.live_ticket != data.get("prompt_id"):
                    self.live_ticket = data.get("prompt_id")
                    self.live = (str(data["node"]), 0, 0, 1) if data.get("node") is not None else None
                if data.get("node") != self.node:
                    self.end_node(now, complete=True)
                    self.node, self.node_started, self.step = data.get("node"), now, None
            elif kind == "progress":
                value, maximum = data.get("value"), data.get("max")
                node = data.get("node") or self.node
                if node is not None and isinstance(value, (int, float)) and isinstance(maximum, (int, float)):
                    old = self.live if self.live_ticket == data.get("prompt_id") else None
                    self.live_ticket = data.get("prompt_id")
                    cycle = old[3] + int(value < old[1] and old[1] == old[2]) if old and old[0] == str(node) else 1
                    self.live = (str(node), value, maximum, cycle)
                if self.step and isinstance(value, (int,float)) and value == self.step[0]+1 and maximum == self.step[2]:
                    self.owner.write("steps.jsonl", {"prompt_index": self.info["index"], "node": self.node,
                        "step": value, "max": maximum, "elapsed_step_ms": round((now-self.step[1])*1000)})
                self.step = (value, now, maximum)
            elif kind in ("execution_success","execution_error","execution_interrupted"):
                self.live = None
                self.end_node(now, complete=kind == "execution_success")
                self.info["execution_finished"] = kind
                self.finished.set()

    def end_node(self, now, complete):
        if self.node is not None:
            node = {"id": self.node, "class_type": self.graph.get(str(self.node), {}).get("class_type"),
                    "elapsed_ms": round((now-self.node_started)*1000), "complete": complete}
            self.info["nodes"].append(node)
            self.owner.event("node_observed", prompt_index=self.info["index"], **node)
        self.node, self.node_started, self.step = None, None, None

    @quiet
    def close(self):
        # Allow already queued completion events to drain without awaiting generation.
        if self.ws and self.info.get("history_saved"):
            self.finished.wait(.25)
        self.stop.set()
        if self.ws:
            self.ws.close(timeout=.2)
        if self.thread:
            self.thread.join(2)
        with self.owner.lock:
            self.end_node(time.monotonic(), complete=False)
