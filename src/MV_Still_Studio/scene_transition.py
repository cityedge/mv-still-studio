"""Visual transitions between two adjacent timeline cues; durations are in project frames."""
from fractions import Fraction
import json


EFFECTS = ("cut", "fade", "fade_white", "fade_black", "fade_blur",
           "wipe_left", "wipe_right", "wipe_up", "wipe_down",
           "slide_left", "slide_right", "slide_up", "slide_down",
           "push_left", "push_right", "push_up", "push_down", "center_open")


def ensure_schema(c):
    if "next_transition" not in {r[1] for r in c.execute("PRAGMA table_info(cuts)")}:
        c.execute("ALTER TABLE cuts ADD COLUMN next_transition TEXT NOT NULL DEFAULT '{}'")


def boundaries(cues, fps, rows):
    result = {}
    for left, right in zip(cues, cues[1:]):
        cid, following = left["id"], right["id"]
        edge, start, end, next_start = (round(Fraction(int(ms)*fps, 1000)) for ms in
                                        (left["end"], left["start"], right["end"], right["start"]))
        limit = min(edge-start, end-next_start)
        if edge != next_start or limit < 1 or cid not in rows or following not in rows:
            continue
        row = rows[cid]
        saved = json.loads(row["next_transition"]) if "next_transition" in row.keys() else {}
        if saved.get("to") != following or limit<2:
            saved = {}
        result[cid] = {"to": following, "max_frames": limit, "effect": saved.get("effect", "cut"),
                       "frames": min(saved.get("frames", 8), limit)}
    return result


def save(c, pid, body, cues, revision, fps):
    cid = body["cut"]
    rows = {row["id"]: row for row in c.execute("SELECT * FROM cuts WHERE pid=? AND archived=0", (pid,))}
    current = boundaries(cues, fps, rows).get(cid)
    if not current or revision != body.get("revision") or current != body.get("original"):
        raise ValueError("境界が変更されています。開き直してください / Boundary changed. Reopen its settings.")
    effect, frames = body["effect"], body["frames"]
    if effect not in EFFECTS or type(frames) is not int or not 2 <= frames <= current["max_frames"]:
        raise ValueError("切替効果とフレーム数を確認してください / Invalid transition or duration")
    value = {} if effect == "cut" else {"to": current["to"], "effect": effect, "frames": frames}
    changed = c.execute("UPDATE cuts SET next_transition=? WHERE pid=? AND id=? AND next_transition=?",
                        (json.dumps(value), pid, cid, rows[cid]["next_transition"])).rowcount
    if not changed:
        raise ValueError("境界を開き直してください / Reopen the boundary settings")


def export_edges(segments, options, boundaries, fps, project_fps):
    edges = {}
    for i in range(len(segments)-1):
        setting = boundaries.get(options.get(str(i), {}).get("scene"))
        if not setting or setting["effect"] == "cut" or setting["to"] != options.get(str(i+1), {}).get("scene"):
            continue
        frames = min(round(Fraction(setting["frames"])*fps/project_fps), segments[i][2], segments[i+1][2])
        if frames >= 2:
            edges[str(i)] = {"effect": setting["effect"], "frames": frames}
    return edges
