"""Portable read-only summaries and explicit diagnostic exports (no media)."""
import csv
import io
import json
from pathlib import Path
import re
import uuid
import zipfile

import project_store


def validate_job(job):
    if job and not re.fullmatch(r"[0-9a-f]{32}", job):
        raise ValueError("Invalid job ID")


def summaries(root, job=""):
    validate_job(job)
    folder = Path(root)/job if job else Path(root)
    pattern = "diagnostics/*/summary.json" if job else "*/diagnostics/*/summary.json"
    rows = []
    for path in folder.glob(pattern):
        if not path.resolve().is_relative_to(Path(root).resolve()):
            continue
        try:
            value = json.loads(path.read_text("utf-8"))
            if isinstance(value, dict) and value.get("schema") == 1:
                value["record_path"] = path.parent.relative_to(root).as_posix()
                rows.append(value)
        except (OSError, ValueError):
            continue
    return sorted(rows, key=lambda x:str(x.get("started_at", "")), reverse=True)


def compact(row):
    result = {k:v for k,v in row.items() if k not in ("snapshot", "comfy_environment", "studio", "prompts")}
    prompts = row.get("prompts", [])
    result["models"] = sorted({model for p in prompts for model in p.get("models", [])})
    if not result["models"] and row.get("snapshot", {}).get("model"):
        result["models"] = [row["snapshot"]["model"]]
    nodes = [n for p in prompts for n in p.get("nodes", []) if n.get("complete")]
    samplers = [n for n in nodes if "sampler" in (n.get("class_type") or "").lower()]
    result["sampling_ms"] = sum(n["elapsed_ms"] for n in samplers) if samplers else None
    result["cached_nodes"] = sum(len(p.get("cached", [])) for p in prompts) if prompts else None
    result["parameters"] = [p.get("parameters", {}) for p in prompts]
    result["graphs"] = [p.get("graph_sha256") for p in prompts]
    return result


def comparison(rows):
    output = io.StringIO(newline="")
    fields = ["started_at","project","cut","family","mode","job","run","status","seed","edit_seed", "models",
              "elapsed_ms","queued_ms","sampling_ms","cached_nodes","samples","peaks","parameters","graphs",
              "snapshot_sha256","previous_job","handoff","server","session","sources","warnings","record_path"]
    writer = csv.DictWriter(output, fields, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        flat = compact(row)
        for key, value in flat.items():
            if isinstance(value, (dict,list)):
                flat[key] = json.dumps(value, ensure_ascii=False)
            elif isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
                flat[key] = "'" + value  # Safe when a prompt/model name is opened in a spreadsheet.
        writer.writerow(flat)
    return output.getvalue().encode("utf-8")


def export(root, fmt, job=""):
    if fmt not in ("csv", "zip"):
        raise ValueError("Unknown diagnostic export")
    ctx = project_store.current()
    if not ctx or not ctx.id or ctx.readonly:
        raise ValueError("書き込み可能な作品を開いてください / Open a writable project")
    rows = summaries(root, job)
    name = uuid.uuid4().hex+"."+fmt
    target = ctx.paths.resolve("exports", "diagnostics", name)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".part")
    try:
        if fmt == "csv":
            temp.write_bytes(comparison(rows))
        else:
            with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("comparison.csv", comparison(rows))
                archive.writestr("README.txt", "Generation observations; no media or model weights.\n"
                    "Memory and console logs describe a server/host interval, not exclusive ownership by this job.\n"
                    "Node/step timings are observed wall time. Empty values are unavailable, not zero.\n"
                    "Running records may be incomplete. Original prompts, settings and local environment paths are included.\n")
                for row in rows:
                    folder = Path(root)/row["record_path"]
                    for path in sorted(folder.iterdir()):
                        if path.suffix not in (".json", ".jsonl") or not path.is_file() or not path.resolve().is_relative_to(Path(root).resolve()):
                            continue
                        archive.write(path, path.relative_to(root).as_posix())
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return {"path": ctx.paths.relative(target), "url": "/api/diagnostics/file?name="+name, "count": len(rows)}


def file(name):
    if not re.fullmatch(r"[0-9a-f]{32}\.(csv|zip)", name):
        raise ValueError("Invalid diagnostic export name")
    ctx = project_store.current()
    if not ctx or not ctx.id:
        raise ValueError("Open a project")
    return ctx.paths.resolve("exports", "diagnostics", name)
