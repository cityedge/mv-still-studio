"""Project delivery geometry and timeline time conversions."""
import json


# Defaults for projects without saved video settings.
DEFAULT_CANVAS = {"width": 768, "height": 384, "fps": 24}


def read_project(c, pid):
    """Read media settings without interpreting an engine bundle or opening a workflow."""
    row = c.execute("SELECT config,audio,name FROM motion_projects WHERE pid=?", (pid,)).fetchone()
    if row is None:
        return dict(DEFAULT_CANVAS), "", ""
    return {**DEFAULT_CANVAS, **json.loads(row["config"])}, row["audio"], row["name"]


def frame(ms, fps):
    return round(int(ms) * int(fps) / 1000)


def stamp(ms):
    seconds, ms = divmod(int(ms), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def project_size(config):
    """Older projects saved only the requested LTX size. Keep their original delivery canvas."""
    if "canvas_size" in config:
        return tuple(config["canvas_size"])
    return tuple(int(config[axis]) // 64 * 64 for axis in ("width", "height"))
