#!/usr/bin/env python3
"""Benchmark driver for the installed Aoman app (talks to its local HTTP API)."""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("AOMAN_BASE", "http://127.0.0.1:17900")
RESULTS = os.environ.get("AOMAN_BENCH_RESULTS", os.path.join("build", "bench-results.json"))

T2V_PROMPT = ("Cinematic shot of a calm mountain lake at sunrise, gentle ripples on the water, "
              "warm golden light breaking through mist, slow push-in camera movement, "
              "natural ambient sounds of wind and distant birds.")
REF_PROMPT = ("[Shot 1] A tranquil mountain lake at sunrise with golden light over the water, "
              "following the composition in <Picture 1>. [Shot 2] At 00:02.500, gentle ripples "
              "spread across the lake while mist drifts through the valley and the camera slowly "
              "pushes in. overall_soundscape: soft wind over water, distant birdsong. "
              "non_diegetic_music: N/A")


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def jreq(method, path, body=None, raw=None, timeout=90):
    headers = {}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif raw is not None:
        data = raw
        headers["Content-Type"] = "application/octet-stream"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {e.code} {path}: {detail}") from e


def overview():
    return jreq("GET", "/api/overview")


def wait_engine(timeout=300):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        try:
            ov = overview()
            e = ov.get("engine", {})
            h = e.get("health") or {}
            state = (e.get("state"), e.get("ready"), e.get("error"))
            if state != last:
                log(f"engine state={state[0]} ready={state[1]} err={state[2]} "
                    f"vramFree={h.get('vram_free_mb')}/{h.get('vram_total_mb')}")
                last = state
            if state[0] == "running" and state[1]:
                return ov
            if state[0] == "error":
                raise RuntimeError(f"engine error: {state[2]}")
        except (urllib.error.URLError, ConnectionError, TimeoutError) as ex:
            log(f"api not ready: {ex}")
        time.sleep(2)
    raise TimeoutError("engine not ready")


def save_result(entry):
    items = []
    if os.path.exists(RESULTS):
        try:
            items = json.load(open(RESULTS, encoding="utf-8"))
        except Exception:
            items = []
    items.append(entry)
    with open(RESULTS, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)


def cmd_wait():
    ov = wait_engine()
    e = ov["engine"]
    print(json.dumps({
        "engine": {k: e.get(k) for k in ("state", "ready", "port", "pid", "health")},
        "models": {"present": ov["models"]["present"], "total": ov["models"]["total"]},
        "settings": ov.get("settingsSummary"),
    }, ensure_ascii=False))


def cmd_overview():
    print(json.dumps(overview(), ensure_ascii=False, indent=1)[:5000])


def parse_patch(spec):
    spec = spec.strip()
    if spec.startswith("{"):
        return json.loads(spec)
    patch = {}
    for part in spec.split(","):
        if not part.strip():
            continue
        key, val = part.split("=", 1)
        key, val = key.strip(), val.strip()
        if val.lower() in ("true", "false"):
            patch[key] = val.lower() == "true"
        else:
            try:
                patch[key] = int(val)
            except ValueError:
                try:
                    patch[key] = float(val)
                except ValueError:
                    patch[key] = val
    return patch


def cmd_settings(patch_json, restart):
    r = jreq("POST", "/api/settings", parse_patch(patch_json))
    log(f"settings patched restartRequired={r.get('restartRequired')} "
        f"vram={r['settings'].get('vramBudget')} ram={r['settings'].get('ramBudget')!r} "
        f"lora={r['settings'].get('loraStrength')}")
    if restart:
        r2 = jreq("POST", "/api/engine/restart", {})
        log(f"restart requested -> {json.dumps(r2, ensure_ascii=False)[:200]}")
        wait_engine()


def cmd_upload(file):
    data = open(file, "rb").read()
    name = os.path.basename(file)
    r = jreq("POST", f"/api/upload?kind=image&name={urllib.parse.quote(name)}", raw=data)
    log(f"uploaded {name} size={len(data)} -> {json.dumps(r, ensure_ascii=False)}")
    print("UPLOAD=" + json.dumps(r, ensure_ascii=False))


def cmd_run(label, steps, frames, size, seed, mode):
    payload = {"size": size, "frames": int(frames), "steps": int(steps),
               "seed": int(seed), "audio": "generate", "prompt": T2V_PROMPT}
    if mode == "ref":
        payload["prompt"] = REF_PROMPT
        payload["refs"] = [{"kind": "image",
                            "stored": os.environ["REF_STORED"],
                            "name": os.environ.get("REF_NAME", "lake.png")}]
    elif mode == "i2v":
        payload["first_frame"] = {"stored": os.environ["FF_STORED"],
                                  "name": os.environ.get("FF_NAME", "frame.png")}
    ov = overview()
    e = ov["engine"]
    log(f"=== {label} mode={mode} steps={steps} frames={frames} size={size} seed={seed} "
        f"engine={e.get('state')}/{e.get('ready')} vramBudget={ov.get('settingsSummary', {}).get('vramBudget')}")
    t0 = time.time()
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    entry = {"label": label, "mode": mode, "startedAt": started, "payload": payload}
    try:
        r = jreq("POST", "/api/generate", payload)
        job = r["job"]
        jid = job["id"]
        entry["jobId"] = jid
        log(f"submitted job={jid}")
        last = None
        last_log = 0.0
        while time.time() - t0 < 1200:
            j = jreq("GET", f"/api/jobs/{jid}")
            if isinstance(j.get("job"), dict):
                j = j["job"]
            status = j.get("status")
            prog = j.get("progress")
            now = time.time()
            if (status, prog) != last and (now - last_log >= 4 or status in ("completed", "failed")):
                log(f"job {status} progress={prog} telaId={j.get('telaId')} err={j.get('error')}")
                last = (status, prog)
                last_log = now
            if status in ("completed", "failed"):
                file_size = j.get("fileSize")
                if file_size is None and status == "completed":
                    try:
                        lib = jreq("GET", "/api/library")
                        for item in lib.get("items", []):
                            if item.get("id") == jid:
                                file_size = item.get("fileSize")
                                break
                    except Exception:
                        pass
                entry.update({
                    "wallS": round(now - t0, 1),
                    "status": status,
                    "durationS": j.get("durationS"),
                    "progress": prog,
                    "file": j.get("file"),
                    "fileSize": file_size,
                    "url": j.get("url"),
                    "telaId": j.get("telaId"),
                    "error": j.get("error"),
                    "createdAt": j.get("createdAt"),
                    "startedAtJob": j.get("startedAt"),
                    "finishedAt": j.get("finishedAt"),
                })
                log(f"RESULT {label}: {status} wall={entry['wallS']}s durationS={entry['durationS']} "
                    f"file={entry['file']} size={entry['fileSize']} err={entry['error']}")
                save_result(entry)
                print("RESULT_JSON=" + json.dumps(entry, ensure_ascii=False))
                return
            time.sleep(2.5)
        raise TimeoutError("job timed out")
    except Exception as ex:
        entry.update({"status": "driver_error", "wallS": round(time.time() - t0, 1), "error": repr(ex)})
        log(f"DRIVER ERROR {label}: {ex!r}")
        save_result(entry)
        raise


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "wait"
    if cmd == "wait":
        cmd_wait()
    elif cmd == "overview":
        cmd_overview()
    elif cmd == "settings":
        cmd_settings(sys.argv[2], len(sys.argv) > 3 and sys.argv[3] == "restart")
    elif cmd == "upload":
        cmd_upload(sys.argv[2])
    elif cmd == "run":
        cmd_run(*sys.argv[2:])
    else:
        raise SystemExit(f"unknown command {cmd}")
