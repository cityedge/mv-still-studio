"""Scene overrides for generation padding; committed jobs keep resolved snapshots."""
import json

KEYS = ("pre_frames", "tail_loss_frames")


def ensure_schema(c):
    if "video_padding" not in {r[1] for r in c.execute("PRAGMA table_info(cuts)")}:
        c.execute("ALTER TABLE cuts ADD COLUMN video_padding TEXT NOT NULL DEFAULT '{}'")


def validate(values):
    if not isinstance(values, dict) or any(k not in KEYS for k in values):
        raise ValueError("追加フレーム設定を確認してください / Invalid extra-frame settings")
    result = {k:values.get(k) for k in KEYS}
    if any(v is not None and (type(v) is not int or not 0 <= v <= 250) for v in result.values()):
        raise ValueError("追加フレームは0〜250の整数です / Extra frames must be integers from 0 to 250")
    return result


def overrides(row):
    # Read-only projects created before this column was introduced still use defaults.
    return validate(json.loads(row["video_padding"]) if "video_padding" in row.keys() else {})


def effective(cfg, row):
    return {**cfg, **{k:v for k,v in overrides(row).items() if v is not None}}


def values(cfg):
    return {k:cfg[k] for k in KEYS}


def save(c, pid, cid, data, original):
    row = c.execute("SELECT * FROM cuts WHERE pid=? AND id=? AND archived=0",(pid,cid)).fetchone()
    if not row:
        raise ValueError("シーンがありません / Unknown active scene")
    updated = validate(data)
    if overrides(row) != validate(original):
        raise ValueError("追加フレームが更新済みです。開き直してください / Extra-frame settings changed; reopen the dialog")
    ensure_schema(c)
    c.execute("UPDATE cuts SET video_padding=? WHERE pid=? AND id=?",(json.dumps(updated),pid,cid))
