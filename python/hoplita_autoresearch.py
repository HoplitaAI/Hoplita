#!/usr/bin/env python3
import contextlib
import fnmatch
import hashlib
import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid

import hoplita_paths


DIRECTIONS = ("max", "min")
DEFAULT_VERIFIERS = 3
DEFAULT_VERIFY_HOURS = 2
NETWORKS = ("loopback", "open")
RUNNERS = ("container", "host")
SIDES = ("both", "each")
MAX_ROUNDS = 50
JUDGE_USES = ("metric", "constraint")
JUDGE_REPEAT = 2
JUDGE_MAX_CASES = 40
JUDGE_NO_WORSE = 0.05
EVIDENCE_MAX_BYTES = 4_000_000
SCRIPT_NAME = "evaluator.py"
JOIN_MODES = ("open", "approval")
PLATFORM_KEYS = {"cpu": str, "arch": str, "os": str,
                 "min_ram_gb": (int, float), "min_cores": int}
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_DIGEST_RE = re.compile(r"@sha256:[0-9a-f]{64}$")


class CardError(ValueError):
    pass


def validate_card(card):
    errs = []
    if not isinstance(card, dict):
        return ["the card must be an object"]

    def need(key, kind, what):
        v = card.get(key)
        if not isinstance(v, kind) or (isinstance(v, str) and not v.strip()):
            errs.append(f"'{key}' must be {what}")
            return None
        return v

    solo = card.get("solo", False)
    if not isinstance(solo, bool):
        errs.append("'solo' must be true or false")
        solo = False
    cid = need("id", str, "a short lowercase name (letters, digits, dashes)")
    if cid and not _ID_RE.match(cid):
        errs.append("'id' must be 2-63 lowercase letters, digits or dashes")
    v = card.get("version")
    if not isinstance(v, int) or isinstance(v, bool) or v < 1:
        errs.append("'version' must be an integer from 1")
    need("owner", str, "the owner's handle")
    need("objective", str, "one sentence saying what is improved")
    t = card.get("target")
    if t is not None and (not isinstance(t, (int, float)) or isinstance(t, bool)):
        errs.append("'target' must be a number or absent")
    m = need("metric", dict, "an object with name, unit and direction")
    if m is not None:
        if not isinstance(m.get("name"), str) or not m.get("name"):
            errs.append("'metric.name' must be a text")
        if not isinstance(m.get("unit"), str):
            errs.append("'metric.unit' must be a text")
        if m.get("direction") not in DIRECTIONS:
            errs.append("'metric.direction' must be 'max' or 'min'")
    mi = card.get("min_improvement")
    if not isinstance(mi, (int, float)) or isinstance(mi, bool) or mi <= 0:
        errs.append("'min_improvement' must be a positive percentage")
    p = card.get("platform", {})
    if not isinstance(p, dict):
        errs.append("'platform' must be an object (empty for any machine)")
    else:
        for k, val in p.items():
            if k not in PLATFORM_KEYS:
                errs.append(f"'platform.{k}' is not a platform key; they are "
                            + ", ".join(sorted(PLATFORM_KEYS)))
            elif not isinstance(val, PLATFORM_KEYS[k]) or isinstance(val, bool):
                errs.append(f"'platform.{k}' has the wrong kind")
    b = need("baseline", dict, "an object with repo and commit")
    if b is not None:
        if not isinstance(b.get("repo"), str) or not b.get("repo"):
            errs.append("'baseline.repo' must be a repository URL or path")
        if not isinstance(b.get("commit"), str) or not _SHA_RE.match(b.get("commit") or ""):
            errs.append("'baseline.commit' must be a full commit hash, never a branch")
    ed = card.get("editable")
    if (not isinstance(ed, list) or not ed
            or not all(isinstance(x, str) and x.strip() for x in ed)):
        errs.append("'editable' must be a list of paths or patterns a candidate may change")
    else:
        for x in ed:
            if x.startswith("/") or ".." in x.split("/"):
                errs.append(f"'editable' entry {x!r} must be relative and stay inside the tree")
    e = need("evaluator", dict, "an object with image, command and timeout_s")
    runner = "container"
    if e is not None:
        runner = e.get("runner", "container")
        if runner not in RUNNERS:
            errs.append("'evaluator.runner' must be 'container' or 'host'")
        elif runner == "host" and not solo:
            errs.append("'evaluator.runner' 'host' runs the command on every member's machine "
                        "outside a container; only a solo card may use it")
        img = e.get("image")
        if runner == "container" and (not isinstance(img, str) or not _DIGEST_RE.search(img)):
            errs.append("'evaluator.image' must be pinned by digest (name@sha256:...)")
        mod = e.get("model")
        if mod is not None and (not isinstance(mod, str) or not mod.strip()):
            errs.append("'evaluator.model' must be the name of a model, or absent")
        if not isinstance(e.get("gpu", False), bool):
            errs.append("'evaluator.gpu' must be true or false")
        if mod and runner == "container" and card.get("network", "loopback") == "loopback":
            errs.append("an evaluator that calls a model needs 'network' 'open' to reach it")
        script = e.get("script")
        if script is not None and (not isinstance(script, str) or not script.strip()):
            errs.append("'evaluator.script' must be the evaluator's Python source, or absent")
        cmd = e.get("command")
        if cmd is None and script:
            pass
        elif (not isinstance(cmd, list) or not cmd
                or not all(isinstance(x, str) for x in cmd)):
            errs.append("'evaluator.command' must be a list of strings, or absent "
                        "with 'evaluator.script'")
        to = e.get("timeout_s")
        if not isinstance(to, int) or isinstance(to, bool) or to < 1:
            errs.append("'evaluator.timeout_s' must be a positive integer")
        sides = e.get("sides", "both")
        if sides not in SIDES:
            errs.append("'evaluator.sides' must be 'both' or 'each'")
        rn = e.get("rounds", 1)
        if not isinstance(rn, int) or isinstance(rn, bool) or not 1 <= rn <= MAX_ROUNDS:
            errs.append(f"'evaluator.rounds' must be an integer from 1 to {MAX_ROUNDS}")
        tol = e.get("tolerance", 0)
        if (not isinstance(tol, (int, float)) or isinstance(tol, bool)
                or not math.isfinite(tol) or tol < 0):
            errs.append("'evaluator.tolerance' must be a number from 0")
        kw = e.get("keep_work", False)
        if not isinstance(kw, bool):
            errs.append("'evaluator.keep_work' must be true or false")
        elif kw and runner != "host":
            errs.append("'evaluator.keep_work' keeps builds between runs on this machine; "
                        "it needs the 'host' runner")
        if sides == "each" and card.get("judge") is not None:
            errs.append("a judge reads both versions side by side; a judged card's "
                        "evaluator has 'sides' 'both'")
    jd = card.get("judge")
    if jd is not None:
        if not isinstance(jd, dict):
            errs.append("'judge' must be an object with criteria, model and use, or absent")
        else:
            if not isinstance(jd.get("criteria"), str) or not jd["criteria"].strip():
                errs.append("'judge.criteria' must say in words what makes a version better")
            if not isinstance(jd.get("model"), str) or not jd["model"].strip():
                errs.append("'judge.model' must name the model that judges")
            if jd.get("use", "metric") not in JUDGE_USES:
                errs.append("'judge.use' must be 'metric' or 'constraint'")
            elif jd.get("use", "metric") == "metric" and m is not None \
                    and m.get("direction") != "max":
                errs.append("a judged metric is a score, better when higher: "
                            "'metric.direction' must be 'max'")
            r = jd.get("repeat", JUDGE_REPEAT)
            if not isinstance(r, int) or isinstance(r, bool) or not 1 <= r <= 6:
                errs.append("'judge.repeat' must be an integer from 1 to 6")
    if card.get("network", "loopback") not in NETWORKS:
        errs.append("'network' must be 'loopback' or 'open'")
    elif runner == "host" and card.get("network") == "loopback":
        errs.append("an evaluator on this machine cannot be kept off the network; "
                    "'network' 'loopback' needs the container runner")
    if solo:
        return errs
    need("risk_notice", str, "what runs on a participant's machine, in plain words")
    ver = card.get("verification")
    if not isinstance(ver, dict) or not isinstance(ver.get("k"), int) or ver.get("k", 0) < 1:
        errs.append("'verification.k' must be an integer from 1")
    else:
        n = ver.get("n", max(DEFAULT_VERIFIERS, ver["k"]))
        if not isinstance(n, int) or isinstance(n, bool) or n < ver["k"]:
            errs.append("'verification.n' must be an integer no smaller than 'verification.k'")
        th = ver.get("timeout_h", DEFAULT_VERIFY_HOURS)
        if not isinstance(th, (int, float)) or isinstance(th, bool) or th <= 0:
            errs.append("'verification.timeout_h' must be a positive number of hours")
    j = card.get("joins", {"mode": "open"})
    if not isinstance(j, dict) or j.get("mode", "open") not in JOIN_MODES:
        errs.append("'joins.mode' must be 'open' or 'approval'")
    else:
        for lst in ("allow", "deny"):
            if not isinstance(j.get(lst, []), list):
                errs.append(f"'joins.{lst}' must be a list of handles")
    vis = card.get("visibility", "contacts")
    if not (vis in ("public", "contacts")
            or (isinstance(vis, list) and all(isinstance(x, str) for x in vis))):
        errs.append("'visibility' must be 'public', 'contacts' or a list of handles")
    exp = card.get("expires")
    if not isinstance(exp, str) or not re.match(r"^\d{4}-\d{2}-\d{2}$", exp):
        errs.append("'expires' must be a date, YYYY-MM-DD")
    return errs


def card_key(card):
    return f"{card['id']}@{card['version']}"


def sign_card(card, sign_priv_b64):
    errs = validate_card(card)
    if errs:
        raise CardError("; ".join(errs))
    import hoplita_crypto
    return hoplita_crypto.sign_attestation(sign_priv_b64, card)


def open_card(attestation, sign_pub_b64):
    import hoplita_crypto
    card = hoplita_crypto.verify_attestation(sign_pub_b64, attestation)
    if card is None:
        raise CardError("the card's signature is not its owner's")
    errs = validate_card(card)
    if errs:
        raise CardError("; ".join(errs))
    return card


def join_allowed(card, handle):
    j = card.get("joins") or {}
    if handle in (j.get("deny") or []):
        return False
    if handle in (j.get("allow") or []):
        return True
    return j.get("mode", "open") == "open"



def fingerprint():
    cpu = ""
    ram_gb = 0.0
    sysname = platform.system().lower()
    try:
        if sysname == "linux":
            with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.lower().startswith(("model name", "hardware", "cpu model")):
                        cpu = line.split(":", 1)[1].strip()
                        break
            with open("/proc/meminfo", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        ram_gb = int(line.split()[1]) / (1024 * 1024)
                        break
        elif sysname == "darwin":
            cpu = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"],
                                 capture_output=True, text=True, timeout=5).stdout.strip()
            mem = subprocess.run(["sysctl", "-n", "hw.memsize"],
                                 capture_output=True, text=True, timeout=5).stdout.strip()
            ram_gb = int(mem or 0) / (1024 ** 3)
        elif sysname == "windows":
            import ctypes

            class _MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = _MS()
            ms.dwLength = ctypes.sizeof(_MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
            ram_gb = ms.ullTotalPhys / (1024 ** 3)
    except Exception:
        pass
    if not cpu:
        cpu = platform.processor() or ""
    return {"cpu": cpu, "arch": platform.machine().lower(), "os": sysname,
            "kernel": platform.release(), "cores": os.cpu_count() or 0,
            "ram_gb": round(ram_gb, 1), "gpu": _gpu_kind(sysname)}


def _gpu_kind(sysname):
    if shutil.which("nvidia-smi"):
        return "cuda"
    if sysname == "darwin" and platform.machine().lower() in ("arm64", "aarch64"):
        return "metal"
    return ""


def platform_misses(card, fp=None):
    fp = fp or fingerprint()
    out = []
    ev = card.get("evaluator") or {}
    if ev.get("gpu"):
        have = fp.get("gpu") or ""
        if have is True:
            have = "cuda"
        if ev.get("runner", "container") == "container" and have != "cuda":
            out.append("needs an NVIDIA GPU for its container (nvidia-smi), this machine "
                       + ("has Apple's, which only the 'host' runner reaches" if have == "metal"
                          else "has none"))
        elif not have:
            out.append("needs a GPU (NVIDIA, or Apple silicon), this machine has none")
    for k, want in (card.get("platform") or {}).items():
        if k == "min_ram_gb":
            if (fp.get("ram_gb") or 0) < want:
                out.append(f"needs {want} GB of RAM, this machine has {fp.get('ram_gb')}")
        elif k == "min_cores":
            if (fp.get("cores") or 0) < want:
                out.append(f"needs {want} cores, this machine has {fp.get('cores')}")
        elif str(want).lower() not in str(fp.get(k) or "").lower():
            out.append(f"needs {k} '{want}', this machine has '{fp.get(k) or 'unknown'}'")
    return out



_T975 = ((1, 12.706), (2, 4.303), (3, 3.182), (4, 2.776), (5, 2.571), (6, 2.447),
         (7, 2.365), (8, 2.306), (9, 2.262), (10, 2.228), (11, 2.201), (12, 2.179),
         (13, 2.160), (14, 2.145), (15, 2.131), (16, 2.120), (17, 2.110), (18, 2.101),
         (19, 2.093), (20, 2.086), (21, 2.080), (22, 2.074), (23, 2.069), (24, 2.064),
         (25, 2.060), (26, 2.056), (27, 2.052), (28, 2.048), (29, 2.045), (30, 2.042),
         (40, 2.021), (60, 2.000), (120, 1.980))


def _t975(df):
    q = 1.960
    for d, v in reversed(_T975):
        if df >= d:
            return v
    return _T975[0][1] if df > 0 else q


def _mean_var(xs):
    n = len(xs)
    m = sum(xs) / n
    v = sum((x - m) ** 2 for x in xs) / (n - 1) if n > 1 else 0.0
    return m, v


class ResultError(ValueError):
    pass


def read_result(obj, need_metric=True):
    if not isinstance(obj, dict):
        raise ResultError("the result must be a JSON object")
    cons = obj.get("constraints", {})
    if not isinstance(cons, dict) or not all(isinstance(v, bool) for v in cons.values()):
        raise ResultError("'constraints' must map names to true or false")
    if not isinstance(obj.get("paired", False), bool):
        raise ResultError("'paired' must be true or false")
    scale = obj.get("scale")
    if scale is not None and (not isinstance(scale, (int, float)) or isinstance(scale, bool)
                              or not math.isfinite(scale) or scale <= 0):
        raise ResultError("'scale' must be a positive number: the measure's whole range")
    met = obj.get("metric")
    if met is None and not need_metric:
        return {"constraints": cons, "standard": [], "candidate": [],
                "env": obj.get("env") or {}, "paired": False}
    if not isinstance(met, dict):
        raise ResultError("'metric' must hold 'standard' and 'candidate' sample lists")
    out = {}
    for side in ("standard", "candidate"):
        xs = met.get(side)
        if (not isinstance(xs, list) or not xs
                or not all(isinstance(x, (int, float)) and not isinstance(x, bool)
                           and math.isfinite(x) for x in xs)):
            raise ResultError(f"'metric.{side}' must be a non-empty list of numbers")
        out[side] = [float(x) for x in xs]
    paired = bool(obj.get("paired"))
    if paired and len(out["standard"]) != len(out["candidate"]):
        raise ResultError("'paired' lists must hold the same number of samples")
    res = {"constraints": cons, "standard": out["standard"],
           "candidate": out["candidate"], "env": obj.get("env") or {}, "paired": paired}
    if scale is not None:
        res["scale"] = float(scale)
    return res


def verdict(result, direction, min_improvement):
    r = result if "standard" in result and "candidate" in result else read_result(result)
    failed = sorted(k for k, ok in r["constraints"].items() if not ok)
    ms, vs = _mean_var(r["standard"])
    mc, vc = _mean_var(r["candidate"])
    ns, nc = len(r["standard"]), len(r["candidate"])
    out = {"constraints_failed": failed, "standard_mean": ms, "candidate_mean": mc,
           "n_standard": ns, "n_candidate": nc}
    scale_of = r.get("scale")
    if ms == 0 and not scale_of:
        out.update(improved=False, gain_pct=None, ci95_pct=None,
                   why="the standard measured 0, so a gain has no percentage")
        return out
    diff = (mc - ms) if direction == "max" else (ms - mc)
    a, b = vs / ns, vc / nc
    se = math.sqrt(a + b)
    if r.get("paired") and ns == nc:
        ds = [(c - s) if direction == "max" else (s - c)
              for s, c in zip(r["standard"], r["candidate"])]
        _m, vd = _mean_var(ds)
        se = math.sqrt(vd / ns)
        half = _t975(ns - 1) * se if se > 0 else 0.0
        out["paired"] = True
    elif se > 0:
        df_den = ((a * a) / (ns - 1) if ns > 1 else 0) + ((b * b) / (nc - 1) if nc > 1 else 0)
        df = ((a + b) ** 2 / df_den) if df_den > 0 else 1
        half = _t975(df) * se
    else:
        half = 0.0
    scale = 100.0 / (float(scale_of) if scale_of else abs(ms))
    gain = diff * scale
    lo, hi = (diff - half) * scale, (diff + half) * scale
    out.update(gain_pct=round(gain, 4), ci95_pct=[round(lo, 4), round(hi, 4)])
    if failed:
        out.update(improved=False, why="constraints failed: " + ", ".join(failed))
    elif gain < min_improvement:
        out.update(improved=False,
                   why=f"gain {gain:.3g}% is under the card's {min_improvement}%")
    elif lo <= 0:
        out.update(improved=False,
                   why=f"the 95% interval of the gain [{lo:.3g}%, {hi:.3g}%] crosses zero")
    else:
        out.update(improved=True, why=f"gain {gain:.3g}%, 95% interval [{lo:.3g}%, {hi:.3g}%]")
    return out



class EvalError(RuntimeError):
    pass


def container_runtime():
    import hoplita_child_image
    return hoplita_child_image.runtime()


_RUNNING = {}
_RUNNING_LOCK = threading.Lock()
_STOPPED = set()

_HOST_ENV = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR",
             "SYSTEMROOT", "SYSTEMDRIVE", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
             "TEMP", "TMP", "COMSPEC", "PATHEXT", "WINDIR")
_LOCAL_HOSTS = ("127.0.0.1", "localhost", "0.0.0.0", "::1", "[::1]")


def _model_env(model, rt=""):
    if not model:
        return {}, []
    url = model.get("base_url") or ""
    extra = []
    if rt:
        from urllib.parse import urlsplit, urlunsplit
        u = urlsplit(url)
        if (u.hostname or "") in _LOCAL_HOSTS:
            if os.path.basename(rt) == "docker":
                host = "host.docker.internal"
                extra = ["--add-host", "host.docker.internal:host-gateway"]
            else:
                host = "host.containers.internal"
                extra = ["--network", "pasta:--map-host-loopback,169.254.1.2"]
            url = urlunsplit(u._replace(netloc=host + (f":{u.port}" if u.port else "")))
    env = {"OPENAI_BASE_URL": url, "OPENAI_API_KEY": model.get("api_key") or "none",
           "AR_MODEL": model.get("model") or "", "OPENAI_MODEL": model.get("model") or ""}
    return env, extra


def _needs_metric(card):
    return (card.get("judge") or {}).get("use", "metric") != "metric" or not card.get("judge")


def read_evidence(out_dir):
    path = os.path.join(out_dir, "evidence.json")
    if not os.path.exists(path):
        return None
    if os.path.getsize(path) > EVIDENCE_MAX_BYTES:
        raise EvalError(f"evidence.json is over {EVIDENCE_MAX_BYTES // 1_000_000} MB")
    try:
        with open(path, encoding="utf-8") as f:
            obj = json.load(f)
    except Exception as e:
        raise EvalError(f"evidence.json is not JSON: {e}")
    cases = obj.get("cases") if isinstance(obj, dict) else obj
    if not isinstance(cases, list) or not cases:
        raise EvalError("evidence.json must hold a non-empty list of cases")
    out = []
    for n, case in enumerate(cases[:JUDGE_MAX_CASES]):
        if not isinstance(case, dict) or "standard" not in case or "candidate" not in case:
            raise EvalError(f"evidence case {n + 1} must hold what the standard and "
                            "the candidate did")
        out.append({"case": str(case.get("case", n + 1))[:200],
                    "input": case.get("input") or "",
                    "standard": case["standard"], "candidate": case["candidate"]})
    return out


def _read_out(out_dir, returncode, log, need_metric=True):
    obj = _read_json_out(out_dir, returncode, log)
    try:
        res = read_result(obj, need_metric)
    except ResultError as e:
        raise EvalError(f"the evaluator's result is malformed: {e}")
    res["log"] = log
    res["exit"] = returncode
    ev = read_evidence(out_dir)
    if ev is not None:
        res["evidence"] = ev
    return res


def _read_json_out(out_dir, returncode, log):
    path = os.path.join(out_dir, "result.json")
    if not os.path.exists(path):
        err = EvalError(f"the evaluator wrote no result.json in its output directory "
                        f"(exit {returncode}): {log[-1500:]}")
        err.log = log
        raise err
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        err = EvalError(f"result.json is not JSON: {e}")
        err.log = log
        raise err


def _sync_tree(src, dst):
    os.makedirs(dst, exist_ok=True)
    manifest = dst.rstrip(os.sep) + ".files.json"
    try:
        with open(manifest, encoding="utf-8") as f:
            before = set(json.load(f))
    except (OSError, ValueError):
        before = None
    fresh = before is None
    before = before or set()
    now = set()
    changed = []
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d != ".git"]
        rel_root = os.path.relpath(root, src)
        for name in files + [d for d in dirs if os.path.islink(os.path.join(root, d))]:
            rel = os.path.normpath(os.path.join(rel_root, name))
            now.add(rel)
            s, d = os.path.join(src, rel), os.path.join(dst, rel)
            if os.path.islink(s):
                target = os.readlink(s)
                if os.path.islink(d) and os.readlink(d) == target:
                    continue
                changed.append(rel)
                if os.path.lexists(d):
                    shutil.rmtree(d) if os.path.isdir(d) and not os.path.islink(d) else os.remove(d)
                os.makedirs(os.path.dirname(d), exist_ok=True)
                os.symlink(target, d)
                continue
            if (os.path.isfile(d) and not os.path.islink(d)
                    and os.path.getsize(d) == os.path.getsize(s)
                    and _same_bytes(s, d)):
                continue
            changed.append(rel)
            if os.path.lexists(d):
                shutil.rmtree(d) if os.path.isdir(d) and not os.path.islink(d) else os.remove(d)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copyfile(s, d)
            shutil.copymode(s, d)
        dirs[:] = [x for x in dirs if not os.path.islink(os.path.join(root, x))]
    for rel in before - now:
        p = os.path.join(dst, rel)
        changed.append(rel)
        with contextlib.suppress(OSError):
            os.remove(p)
    with open(manifest, "w", encoding="utf-8") as f:
        json.dump(sorted(now), f)
    return None if fresh else sorted(changed)


def _same_bytes(a, b):
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            x, y = fa.read(1 << 20), fb.read(1 << 20)
            if x != y:
                return False
            if not x:
                return True


def _exec(card, trees, name, model, runtime=None, work=None):
    ev = card["evaluator"]
    if ev.get("model") and not model:
        raise EvalError(f"the card's evaluator measures with the model '{ev['model']}' "
                        "and none was given")
    if ev.get("runner", "container") == "host":
        return _exec_host(card, trees, name, model, work)
    return _exec_container(card, trees, name, model, runtime)


@contextlib.contextmanager
def _exec_container(card, trees, name, model, runtime):
    ev = card["evaluator"]
    rt = runtime or container_runtime()
    if not rt:
        raise EvalError("Neither docker nor podman is installed on this machine; "
                        "the card's evaluator runs in a container.")
    out_dir = tempfile.mkdtemp(prefix="hoplita-ar-out-")
    script_dir = None
    command = list(ev.get("command") or [])
    if ev.get("script"):
        script_dir = tempfile.mkdtemp(prefix="hoplita-ar-script-")
        with open(os.path.join(script_dir, SCRIPT_NAME), "w", encoding="utf-8") as f:
            f.write(ev["script"])
        command = command or ["python3", f"/ar/eval/{SCRIPT_NAME}"]
    cmd = [rt, "run", "--rm", "--name", name]
    for k, d in trees.items():
        cmd += ["-v", f"{os.path.abspath(d)}:/ar/{k}:ro", "-e", f"AR_{k.upper()}=/ar/{k}"]
    cmd += ["-v", f"{out_dir}:/ar/out", "-w", "/ar",
            *(["-v", f"{script_dir}:/ar/eval:ro"] if script_dir else []),
            "-e", "AR_OUT=/ar/out",
            "--security-opt", "label=disable"]
    if card.get("network", "loopback") == "loopback":
        cmd += ["--network", "none"]
    if ev.get("gpu"):
        cmd += ["--gpus", "all"] if os.path.basename(rt) == "docker" else ["--device", "nvidia.com/gpu=all"]
    menv, extra = _model_env(model, rt)
    cmd += extra
    for k in menv:
        cmd += ["-e", k]
    cmd += [ev["image"]] + command
    with _RUNNING_LOCK:
        _RUNNING[name] = rt
    try:
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=ev["timeout_s"],
                               env=dict(os.environ, **menv) if menv else None,
                               **hoplita_paths.no_console())
        except subprocess.TimeoutExpired:
            stop(name)
            raise EvalError(f"the evaluator ran past the card's {ev['timeout_s']} s")
        yield out_dir, p.returncode, ((p.stdout or "") + (p.stderr or ""))[-4000:]
    finally:
        with _RUNNING_LOCK:
            _RUNNING.pop(name, None)
        shutil.rmtree(out_dir, ignore_errors=True)
        if script_dir:
            shutil.rmtree(script_dir, ignore_errors=True)


@contextlib.contextmanager
def _exec_host(card, trees, name, model, work=None):
    ev = card["evaluator"]
    kept = bool(work)
    if kept:
        os.makedirs(work, exist_ok=True)
    else:
        work = tempfile.mkdtemp(prefix="hoplita-ar-host-")
    try:
        skip = shutil.ignore_patterns(".git")
        env = {k: os.environ[k] for k in _HOST_ENV if k in os.environ}
        for k, d in trees.items():
            dst = os.path.join(work, k)
            if kept:
                changed = _sync_tree(d, dst)
                listing = os.path.join(work, f"changed-{k}.txt")
                with contextlib.suppress(OSError):
                    os.remove(listing)
                if changed is not None:
                    with open(listing, "w", encoding="utf-8") as f:
                        f.write("".join(c.replace(os.sep, "/") + "\n" for c in changed))
                    env[f"AR_{k.upper()}_CHANGED"] = listing
            else:
                shutil.copytree(d, dst, symlinks=True, ignore=skip)
            env[f"AR_{k.upper()}"] = dst
        out_dir = os.path.join(work, "out")
        shutil.rmtree(out_dir, ignore_errors=True)
        os.makedirs(out_dir)
        env["AR_OUT"] = out_dir
        env.update(_model_env(model)[0])
        command = list(ev.get("command") or [])
        if ev.get("script"):
            with open(os.path.join(work, SCRIPT_NAME), "w", encoding="utf-8") as f:
                f.write(ev["script"])
            command = command or [sys.executable, os.path.join(work, SCRIPT_NAME)]
        group = {"start_new_session": True} if os.name != "nt" else \
            {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
             | getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        try:
            proc = subprocess.Popen(command, cwd=work, env=env, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **group)
        except OSError as e:
            raise EvalError(f"the evaluator's command could not start: {e}")
        with _RUNNING_LOCK:
            _RUNNING[name] = proc
        try:
            out, _ = proc.communicate(timeout=ev["timeout_s"])
        except subprocess.TimeoutExpired:
            stop(name)
            raise EvalError(f"the evaluator ran past the card's {ev['timeout_s']} s")
        yield out_dir, proc.returncode, (out or "")[-4000:]
    finally:
        with _RUNNING_LOCK:
            _RUNNING.pop(name, None)
        if not kept:
            shutil.rmtree(work, ignore_errors=True)


def run_evaluator(card, standard_dir, candidate_dir, name=None, runtime=None, model=None,
                  work=None, cache=None, base_key=None, ref_key=None):
    ev = card["evaluator"]
    name = name or f"hoplita-ar-{uuid.uuid4().hex[:12]}"
    work = work if ev.get("keep_work") else None
    try:
        if ev.get("sides", "both") == "each":
            return measure_each(card, standard_dir, candidate_dir, name, runtime, model,
                                work, cache, base_key, ref_key)
        with _exec(card, {"standard": standard_dir, "candidate": candidate_dir},
                   name, model, runtime, work) as (out_dir, rc, log):
            return _read_out(out_dir, rc, log, _needs_metric(card))
    finally:
        with _RUNNING_LOCK:
            _STOPPED.discard(name)



def read_side(obj):
    if not isinstance(obj, dict):
        raise ResultError("the result must be a JSON object")
    cons = obj.get("constraints", {})
    if not isinstance(cons, dict) or not all(isinstance(v, bool) for v in cons.values()):
        raise ResultError("'constraints' must map names to true or false")
    same = obj.get("same", {})
    if not isinstance(same, dict):
        raise ResultError("'same' must map names to what must stay the same")
    met = obj.get("metric")
    xs = met if isinstance(met, list) else [met]
    if (not xs or not all(isinstance(x, (int, float)) and not isinstance(x, bool)
                          and math.isfinite(x) for x in xs)):
        raise ResultError("'metric' must be a number or a non-empty list of numbers")
    scale = obj.get("scale")
    if scale is not None and (not isinstance(scale, (int, float)) or isinstance(scale, bool)
                              or not math.isfinite(scale) or scale <= 0):
        raise ResultError("'scale' must be a positive number: the measure's whole range")
    out = {"samples": [float(x) for x in xs], "constraints": cons, "same": same}
    if scale is not None:
        out["scale"] = float(scale)
    return out


def _alike(a, b, tol):
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= tol
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_alike(x, y, tol) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_alike(a[k], b[k], tol) for k in a)
    return a == b


def _worse_or_equal(cand, std_mean, direction):
    m = sum(cand) / len(cand)
    return m <= std_mean if direction == "max" else m >= std_mean


def measure_key(card, content):
    how = json.dumps({"evaluator": card["evaluator"], "metric": card["metric"]},
                     sort_keys=True)
    return f"{content}:{hashlib.sha256(how.encode('utf-8')).hexdigest()[:16]}"


def measure_each(card, base_dir, cand_dir, name, runtime=None, model=None, work=None,
                 cache=None, base_key=None, ref_key=None):
    return _measure_each(card, base_dir, cand_dir, name, runtime, model, work,
                         cache, base_key, ref_key)


def _measure_each(card, base_dir, cand_dir, name, runtime, model, work, cache, base_key,
                  ref_key):
    ev = card["evaluator"]
    direction = card["metric"]["direction"]
    rounds = int(ev.get("rounds", 1))
    tol = float(ev.get("tolerance", 0))
    logs = []
    n_run = [0]

    def run(tree_dir, slot):
        with _RUNNING_LOCK:
            if name in _STOPPED:
                raise EvalError("stopped")
        n_run[0] += 1
        with _exec(card, {"tree": tree_dir}, f"{name}-{n_run[0]}", model, runtime,
                   os.path.join(work, slot) if work else None) as (out_dir, rc, log):
            obj = _read_json_out(out_dir, rc, log)
        try:
            got = read_side(obj)
        except ResultError as e:
            err = EvalError(f"the evaluator's result is malformed: {e}")
            err.log = log
            raise err
        logs.append(f"[{slot} {n_run[0]}]\n{log[-1500:]}")
        return got

    def merge(runs):
        out = {"samples": [x for r in runs for x in r["samples"]], "constraints": {},
               "same": runs[0]["same"]}
        for r in runs:
            for k, v in r["constraints"].items():
                out["constraints"][k] = out["constraints"].get(k, True) and v
        for r in runs:
            if r.get("scale"):
                out["scale"] = r["scale"]
        return out

    ref = cache.get(ref_key) if (cache is not None and ref_key) else None

    def same_checks(std, c):
        held = (ref or std)["same"]
        return {f"same as the standard: {k}": (k in c["same"] and _alike(v, c["same"][k], tol))
                for k, v in held.items()}

    def mean(r):
        return sum(r["samples"]) / len(r["samples"])

    def result(std, s, c, paired, cand, rounds_said):
        cons = dict(cand["constraints"])
        cons.update(same_checks(std, cand))
        res = {"constraints": cons, "standard": s, "candidate": c, "paired": paired,
               "env": {}, "log": "\n".join(logs)[-4000:], "exit": 0, "rounds": rounds_said}
        sc = cand.get("scale") or std.get("scale")
        if sc:
            res["scale"] = sc
        res["measure"] = dict(cand, same=(ref or std)["same"])
        return res

    def side_by_side(because):
        a_runs, b_runs = [], []
        for _ in range(rounds):
            a_runs.append(run(base_dir, "standard"))
            b_runs.append(run(cand_dir, "candidate"))
        std, cand = merge(a_runs), merge(b_runs)
        if cache is not None and base_key:
            cache.put(base_key, std)
        said = {"standard": rounds, "candidate": rounds, "side_by_side": because}
        if rounds > 1:
            return result(std, [mean(r) for r in a_runs], [mean(r) for r in b_runs],
                          True, cand, said)
        return result(std, std["samples"], cand["samples"], False, cand, said)

    std = cache.get(base_key) if (cache is not None and base_key) else None
    if std is None:
        return side_by_side("new")
    std_mean = mean(std)
    cand_runs = []
    for i in range(rounds):
        r = run(cand_dir, "candidate")
        cand_runs.append(r)
        if i == 0 and rounds > 1 and (
                not all(r["constraints"].values()) or not all(same_checks(std, r).values())
                or _worse_or_equal(r["samples"], std_mean, direction)):
            break
    cand = merge(cand_runs)
    res = result(std, std["samples"], cand["samples"], False, cand,
                 {"standard": "kept", "candidate": len(cand_runs)})
    if rounds > 1 and len(cand_runs) == rounds and \
            verdict(res, direction, card["min_improvement"])["improved"]:
        return side_by_side("won")
    return res


def stop(name):
    with _RUNNING_LOCK:
        _STOPPED.add(name)
        runs = [n for n in _RUNNING if n.startswith(name + "-")]
    for n in runs:
        _stop_one(n)
    _stop_one(name)


def _stop_one(name):
    with _RUNNING_LOCK:
        rt = _RUNNING.get(name) or container_runtime()
    if isinstance(rt, subprocess.Popen):
        if rt.poll() is None:
            with contextlib.suppress(Exception):
                if os.name != "nt":
                    import signal
                    os.killpg(rt.pid, signal.SIGKILL)
                else:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(rt.pid)],
                                   capture_output=True, timeout=60, **hoplita_paths.no_console())
        with contextlib.suppress(Exception):
            rt.wait(10)
        return
    if rt:
        for args in (["kill", name], ["rm", "-f", name]):
            subprocess.run([rt] + args, capture_output=True, timeout=60,
                           **hoplita_paths.no_console())



class TreeError(RuntimeError):
    pass


def _git(cwd, *args, check=True, timeout=600):
    p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True,
                       timeout=timeout, **hoplita_paths.no_console())
    if check and p.returncode != 0:
        raise TreeError(f"git {' '.join(args[:2])}: {(p.stderr or p.stdout).strip()[:400]}")
    return p.stdout


def in_editable(path, editable):
    path = path.replace("\\", "/")
    for pat in editable:
        pat = pat.replace("\\", "/")
        if any(c in pat for c in "*?["):
            if fnmatch.fnmatchcase(path, pat):
                return True
        else:
            base = pat.rstrip("/")
            if path == base or path.startswith(base + "/"):
                return True
    return False


class Tree:

    def __init__(self, card, root):
        self.card = card
        self.root = root
        self.repo = os.path.join(root, "repo")
        self.standard = os.path.join(root, "standard")
        self.best = os.path.join(root, "best")

    def ready(self):
        return os.path.isdir(os.path.join(self.repo, ".git"))

    def prepare(self):
        if self.ready():
            return
        os.makedirs(self.root, exist_ok=True)
        b = self.card["baseline"]
        p = subprocess.run(["git", "clone", "--quiet", b["repo"], self.repo],
                           capture_output=True, text=True, timeout=1800,
                           **hoplita_paths.no_console())
        if p.returncode != 0:
            raise TreeError(f"could not clone {b['repo']}: {(p.stderr or '').strip()[:400]}")
        _git(self.repo, "config", "user.name", "hoplita-autoresearch")
        _git(self.repo, "config", "user.email", "autoresearch@hoplita.invalid")
        _git(self.repo, "cat-file", "-e", b["commit"] + "^{commit}")
        _git(self.repo, "branch", "-f", "ar/standard", b["commit"])
        _git(self.repo, "checkout", "-q", "-B", "ar/work", b["commit"])
        _git(self.repo, "worktree", "add", "-q", "--detach", self.standard, "ar/standard")
        _git(self.repo, "worktree", "add", "-q", "--detach", self.best, "ar/work")

    def head(self, ref="ar/work"):
        return _git(self.repo, "rev-parse", ref).strip()

    def content(self, ref="ar/work"):
        return _git(self.repo, "rev-parse", ref + "^{tree}").strip()

    def changed_paths(self):
        out = _git(self.repo, "status", "--porcelain", "--untracked-files=all")
        paths = []
        for line in out.splitlines():
            p = line[3:]
            if " -> " in p:
                paths.extend(p.split(" -> "))
            else:
                paths.append(p)
        return [x.strip().strip('"') for x in paths if x.strip()]

    def outside_editable(self, editable=None):
        ed = editable if editable is not None else self.card["editable"]
        return [p for p in self.changed_paths() if not in_editable(p, ed)]

    def discard(self):
        _git(self.repo, "reset", "-q", "--hard", "HEAD")
        _git(self.repo, "clean", "-q", "-fd")

    def keep(self, message):
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", message)
        _git(self.best, "checkout", "-q", "--detach", "ar/work")

    def diff(self, limit=200_000):
        _git(self.repo, "add", "-A", "--intent-to-add")
        d = _git(self.repo, "diff", "--no-color", "HEAD")
        _git(self.repo, "reset", "-q")
        return d if len(d) <= limit else d[:limit] + "\n[... cut]\n"

    def patch_over_standard(self):
        return _git(self.repo, "diff", "--binary", "ar/standard", "ar/work")

    def line_messages(self):
        out = _git(self.repo, "log", "--reverse", "--format=%s", "ar/standard..ar/work")
        return [x for x in out.splitlines() if x.strip()]

    @contextlib.contextmanager
    def candidate(self, patch, editable=None):
        ed = editable if editable is not None else self.card["editable"]
        d = os.path.join(self.root, f"verify-{uuid.uuid4().hex[:10]}")
        tmp = d + ".patch"
        _git(self.repo, "worktree", "add", "-q", "--detach", d, "ar/standard")
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(patch)
            p = subprocess.run(["git", "-C", d, "apply", "--binary", tmp],
                               capture_output=True, text=True, timeout=600,
                               **hoplita_paths.no_console())
            if p.returncode != 0:
                raise TreeError("the patch does not apply on the current standard: "
                                + (p.stderr or "").strip()[:300])
            st = _git(d, "status", "--porcelain", "--untracked-files=all")
            changed = []
            for line in st.splitlines():
                changed.extend(x.strip().strip('"') for x in line[3:].split(" -> "))
            if not changed:
                raise TreeError("the patch changes nothing")
            out = [x for x in changed if x and not in_editable(x, ed)]
            if out:
                raise TreeError("the patch changes paths outside the card's editable ones: "
                                + ", ".join(out[:10]))
            yield d
        finally:
            with contextlib.suppress(OSError):
                os.remove(tmp)
            _git(self.repo, "worktree", "remove", "--force", d, check=False)
            shutil.rmtree(d, ignore_errors=True)

    def apply_standard(self, patch, message):
        tmp = os.path.join(self.root, "standard.patch")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(patch)
        try:
            _git(self.standard, "checkout", "-q", "--detach", "ar/standard")
            _git(self.standard, "apply", "--index", "--binary", tmp)
            _git(self.standard, "commit", "-q", "-m", message)
            new = _git(self.standard, "rev-parse", "HEAD").strip()
            _git(self.repo, "branch", "-f", "ar/standard", new)
            _git(self.standard, "checkout", "-q", "--detach", "ar/standard")
        finally:
            with contextlib.suppress(OSError):
                os.remove(tmp)
        self.discard()
        survived = True
        p = subprocess.run(["git", "-C", self.repo, "rebase", "-q", "ar/standard"],
                           capture_output=True, text=True, timeout=600,
                           **hoplita_paths.no_console())
        if p.returncode != 0:
            subprocess.run(["git", "-C", self.repo, "rebase", "--abort"],
                           capture_output=True, timeout=120, **hoplita_paths.no_console())
            _git(self.repo, "reset", "-q", "--hard", "ar/standard")
            survived = False
        if self.head("ar/work") == self.head("ar/standard"):
            survived = False
        _git(self.best, "checkout", "-q", "--detach", "ar/work")
        return survived



class ChainError(ValueError):
    pass


def patch_sha256(patch):
    return hashlib.sha256(patch.encode("utf-8")).hexdigest()


def measured_fields(res, v):
    return {"value": v.get("candidate_mean"), "base_value": v.get("standard_mean"),
            "samples": {"standard": res["standard"][:200], "candidate": res["candidate"][:200]},
            "constraints": res.get("constraints") or {},
            "eval_log": str(res.get("log") or "")[-6000:],
            **({"scale": res["scale"]} if res.get("scale") else {}),
            **({"rounds": res["rounds"]} if res.get("rounds") else {}),
            **({"judged": res["judged"][:JUDGE_MAX_CASES]} if res.get("judged") else {})}


def _measured(res, v):
    return {"constraints": res.get("constraints") or {},
            "standard": list(res["standard"]), "candidate": list(res["candidate"]),
            "paired": bool(res.get("paired")),
            **({"scale": float(res["scale"])} if res.get("scale") else {}),
            "gain_pct": v["gain_pct"], "ci95_pct": v["ci95_pct"]}


def claim_payload(card, author, base_seq, patch, res, v, explanation, fp=None):
    p = {"typ": "ar_claim", "card": card_key(card), "author": author,
         "base_seq": int(base_seq), "patch_sha256": patch_sha256(patch),
         "explanation": (explanation or "")[:2000],
         "fingerprint": fp if fp is not None else fingerprint(), "ts": int(time.time())}
    p.update(_measured(res, v))
    return p


def check_payload(claim, verifier, res, v, fp=None, note=""):
    p = {"typ": "ar_check", "card": claim["card"], "author": claim["author"],
         "base_seq": claim["base_seq"], "patch_sha256": claim["patch_sha256"],
         "verifier": verifier, "improved": bool(v["improved"]), "why": v["why"],
         "note": (note or "")[:2000],
         "fingerprint": fp if fp is not None else fingerprint(), "ts": int(time.time())}
    p.update(_measured(res, v))
    return p


def open_claim(card, claim_full, key_for):
    import hoplita_crypto
    author = (claim_full.get("author") or "").lower()
    pub = key_for(author, claim_full.get("author_sign_pub") or "")
    p = hoplita_crypto.verify_attestation(pub, claim_full.get("attestation") or "") if pub else None
    if not p:
        raise ChainError(f"the claim is not signed by its author {author}")
    if (p.get("typ") != "ar_claim" or (p.get("author") or "").lower() != author
            or p.get("card") != card_key(card)
            or p.get("patch_sha256") != patch_sha256(claim_full.get("patch") or "")):
        raise ChainError("the signed claim is not about this card and this patch")
    return p


def open_standard(card, std, key_for):
    import hoplita_crypto
    cf = std.get("claim_full") or {}
    claim = open_claim(card, cf, key_for)
    seq = int(std.get("seq") or 0)
    if claim["base_seq"] != seq - 1:
        raise ChainError(f"standard {seq} is built on {claim['base_seq']}, not on {seq - 1}")
    m = card["metric"]
    good = set()
    for ch in cf.get("checks_list") or []:
        who = (ch.get("verifier") or "").lower()
        pub = key_for(who, ch.get("verifier_sign_pub") or "")
        p = hoplita_crypto.verify_attestation(pub, ch.get("attestation") or "") if pub else None
        if not p or p.get("typ") != "ar_check" or (p.get("verifier") or "").lower() != who:
            continue
        if (who == claim["author"].lower() or p.get("card") != claim["card"]
                or p.get("patch_sha256") != claim["patch_sha256"]
                or p.get("base_seq") != claim["base_seq"]):
            continue
        try:
            v = verdict({"constraints": p.get("constraints") or {},
                         "standard": [float(x) for x in p["standard"]],
                         "candidate": [float(x) for x in p["candidate"]],
                         "paired": bool(p.get("paired")),
                         **({"scale": float(p["scale"])} if p.get("scale") else {})},
                        m["direction"], card["min_improvement"])
        except (KeyError, TypeError, ValueError):
            continue
        if v["improved"]:
            good.add(who)
    k = max(1, int((card.get("verification") or {}).get("k") or 1))
    if len(good) < k:
        raise ChainError(f"standard {seq} carries {len(good)} valid reproduction(s); "
                         f"the card asks for {k}")
    return {"seq": seq, "patch": cf["patch"], "explanation": claim.get("explanation") or "",
            "gain_pct": claim.get("gain_pct"), "author": claim["author"],
            "verifiers": sorted(good)}



_KEY_PROVIDER = None
DB_NAME = "hoplita.db"


def set_key_provider(fn):
    global _KEY_PROVIDER
    _KEY_PROVIDER = fn


class StoreError(RuntimeError):
    pass


def _connect(path, key):
    try:
        import sqlcipher3 as c
    except ImportError:
        from pysqlcipher3 import dbapi2 as c
    db = c.connect(path, check_same_thread=False, isolation_level=None, timeout=5)
    db.execute(f"PRAGMA key = \"x'{key}'\"")
    return db


_STORES = {}


def store(home=None):
    if not home:
        home = hoplita_paths.hoplita_base()
    if home not in _STORES:
        _STORES[home] = Store(home)
    return _STORES[home]


@contextlib.contextmanager
def rekeying():
    held = list(_STORES.values())
    for st in held:
        st._lock.acquire()
    try:
        yield
    finally:
        key = _KEY_PROVIDER() if _KEY_PROVIDER else None
        for st in held:
            try:
                if key:
                    old = st._db
                    st._db = _connect(st.path, key)
                    old.close()
            finally:
                st._lock.release()


HEAVY_ATTEMPT_FIELDS = ("diff", "samples", "eval_log", "trace", "reply", "judged")


class Store:

    def __init__(self, home):
        key = _KEY_PROVIDER() if _KEY_PROVIDER else None
        if not key:
            raise StoreError("Autoresearch is kept in the vault, and the vault is not open.")
        os.makedirs(home, exist_ok=True)
        self._lock = threading.RLock()
        self.path = os.path.join(home, DB_NAME)
        self._db = _connect(self.path, key)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript("""
        CREATE TABLE IF NOT EXISTS ar_cards(key TEXT PRIMARY KEY, record TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS ar_standards(card TEXT, seq INTEGER, record TEXT NOT NULL,
                                                PRIMARY KEY(card, seq));
        CREATE TABLE IF NOT EXISTS ar_claims(id TEXT PRIMARY KEY, card TEXT, record TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS ar_attempts(id INTEGER PRIMARY KEY AUTOINCREMENT, card TEXT,
                                               record TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS ar_loops(card TEXT PRIMARY KEY, state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS ar_meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS ar_measures(card TEXT, k TEXT, record TEXT NOT NULL,
                                               PRIMARY KEY(card, k));
        """)

    def meta(self, k, default=None):
        r = self._q("SELECT v FROM ar_meta WHERE k=?", (k,))
        return json.loads(r[0][0]) if r else default

    def set_meta(self, k, v):
        self._q("INSERT OR REPLACE INTO ar_meta(k, v) VALUES(?, ?)", (k, json.dumps(v)))

    def _q(self, sql, args=()):
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def close(self):
        with self._lock:
            self._db.close()

    def put_card(self, key, record):
        self._q("INSERT OR REPLACE INTO ar_cards(key, record) VALUES(?, ?)",
                (key, json.dumps(record)))

    def card(self, key):
        r = self._q("SELECT record FROM ar_cards WHERE key=?", (key,))
        return json.loads(r[0][0]) if r else None

    def cards(self):
        return [json.loads(r[0]) for r in self._q("SELECT record FROM ar_cards ORDER BY key")]

    def drop_card(self, key):
        for t in ("ar_cards", "ar_standards", "ar_claims", "ar_attempts", "ar_loops",
                  "ar_measures"):
            col = "key" if t == "ar_cards" else "card"
            self._q(f"DELETE FROM {t} WHERE {col}=?", (key,))

    def put_standard(self, card, seq, record):
        self._q("INSERT OR REPLACE INTO ar_standards(card, seq, record) VALUES(?, ?, ?)",
                (card, seq, json.dumps(record)))

    def standards(self, card):
        return [json.loads(r[0]) for r in
                self._q("SELECT record FROM ar_standards WHERE card=? ORDER BY seq", (card,))]

    def put_claim(self, cid, card, record):
        self._q("INSERT OR REPLACE INTO ar_claims(id, card, record) VALUES(?, ?, ?)",
                (cid, card, json.dumps(record)))

    def claims(self, card=None):
        rows = (self._q("SELECT record FROM ar_claims WHERE card=? ORDER BY rowid", (card,))
                if card else self._q("SELECT record FROM ar_claims ORDER BY rowid"))
        return [json.loads(r[0]) for r in rows]

    def log_attempt(self, card, entry):
        self._q("INSERT INTO ar_attempts(card, record) VALUES(?, ?)", (card, json.dumps(entry)))

    def attempts(self, card, last=None, light=False):
        rows = self._q("SELECT id, record FROM ar_attempts WHERE card=? ORDER BY id DESC"
                       + (f" LIMIT {int(last)}" if last else ""), (card,))
        out = []
        for i, rec in reversed(rows):
            r = json.loads(rec)
            r["id"] = i
            if light:
                for k in HEAVY_ATTEMPT_FIELDS:
                    r.pop(k, None)
            out.append(r)
        return out

    def attempt(self, card, attempt_id):
        rows = self._q("SELECT id, record FROM ar_attempts WHERE card=? AND id=?",
                       (card, int(attempt_id)))
        if not rows:
            return None
        r = json.loads(rows[0][1])
        r["id"] = rows[0][0]
        return r

    def measures(self, card):
        st = self

        class _Kept:
            def get(self, k):
                r = st._q("SELECT record FROM ar_measures WHERE card=? AND k=?", (card, k))
                return json.loads(r[0][0]) if r else None

            def put(self, k, rec):
                st._q("INSERT OR REPLACE INTO ar_measures(card, k, record) VALUES(?, ?, ?)",
                      (card, k, json.dumps(rec)))
        return _Kept()

    def set_loop(self, card, state, model=None):
        self._q("INSERT OR REPLACE INTO ar_loops(card, state) VALUES(?, ?)",
                (card, json.dumps({"state": state, "model": model})))

    def _loop(self, card):
        r = self._q("SELECT state FROM ar_loops WHERE card=?", (card,))
        return json.loads(r[0][0]) if r else {"state": "stopped", "model": None}

    def loop_state(self, card):
        return self._loop(card)["state"]

    def loop_model(self, card):
        return self._loop(card)["model"]



KEEP, DISCARD, CRASH, REFUSED = "keep", "discard", "crash", "refused"


class Loop:

    def __init__(self, card, tree, propose, log, on_claim=None,
                 evaluate=run_evaluator, on_event=None, measures=None):
        self.measures = measures
        self.card = card
        self.tree = tree
        self.propose = propose
        self.log = log
        self.on_claim = on_claim
        self.evaluate = evaluate
        self.on_event = on_event or (lambda e: None)
        self._stop = threading.Event()
        self._run_name = None

    def stop(self):
        self._stop.set()
        if self._run_name:
            with contextlib.suppress(Exception):
                stop(self._run_name)

    def go(self):
        self._stop.clear()

    def stopped(self):
        return self._stop.is_set()

    def _measure(self, base_dir, candidate_dir=None, base_ref="ar/work"):
        self._run_name = f"hoplita-ar-{uuid.uuid4().hex[:12]}"
        ev = self.card["evaluator"]
        kw = {}
        if ev.get("keep_work"):
            kw["work"] = os.path.join(self.tree.root, "work")
        if ev.get("sides", "both") == "each" and self.measures is not None:
            kw.update(cache=self.measures,
                      base_key=measure_key(self.card, self.tree.content(base_ref)),
                      ref_key=measure_key(self.card,
                                          self.tree.content(self.card["baseline"]["commit"])))
        try:
            return self.evaluate(self.card, base_dir, candidate_dir or self.tree.repo,
                                 self._run_name, **kw)
        finally:
            self._run_name = None

    def reproduce(self, patch):
        m = self.card["metric"]
        with self.tree.candidate(patch, self.card["editable"]) as cand:
            res = self._measure(self.tree.standard, cand, "ar/standard")
        return verdict(res, m["direction"], self.card["min_improvement"]), res

    def step(self, context=None):
        t0 = time.time()
        m = self.card["metric"]
        entry = {"ts": t0, "base": self.tree.head("ar/work"),
                 "standard": self.tree.head("ar/standard")}
        log = self.log

        def done(e):
            e["duration_s"] = round(time.time() - t0, 1)
            log(e)
            return e
        self.on_event({"event": "ar_attempt_start", "phase": "proposing"})
        try:
            got = self.propose(self.tree, context or {})
        except Exception as e:
            self.tree.discard()
            entry.update(status=CRASH, description="", why=f"the proposal failed: {e}")
            return done(entry)
        if isinstance(got, dict):
            desc = got.get("text") or ""
            if got.get("trace"):
                entry["trace"] = got["trace"]
        else:
            desc = got
        entry["reply"] = str(desc or "").strip()[:4000]
        entry["description"] = (entry["reply"].splitlines() or [""])[0][:300]
        if self.stopped():
            self.tree.discard()
            entry.update(status=DISCARD, why="stopped")
            return entry
        out = self.tree.outside_editable(self.card["editable"])
        if out:
            self.tree.discard()
            entry.update(status=REFUSED, why="changed outside the card's editable paths: "
                         + ", ".join(out[:10]))
            return done(entry)
        if not self.tree.changed_paths():
            entry.update(status=REFUSED, why="the proposal changed nothing")
            return done(entry)
        entry["diff"] = self.tree.diff()
        self.on_event({"event": "ar_measuring", "phase": "measuring"})
        try:
            res = self._measure(self.tree.best)
        except Exception as e:
            self.tree.discard()
            if self.stopped():
                entry.update(status=DISCARD, why="stopped")
                return entry
            entry.update(status=CRASH, why=str(e)[:600])
            if isinstance(e, EvalError) and getattr(e, "log", ""):
                entry["eval_log"] = e.log[-6000:]
            return done(entry)
        if self.stopped():
            self.tree.discard()
            entry.update(status=DISCARD, why="stopped")
            return entry
        v = verdict(res, m["direction"], self.card["min_improvement"])
        entry.update(gain_pct=v["gain_pct"], ci95_pct=v["ci95_pct"], why=v["why"],
                     **measured_fields(res, v))
        if not v["improved"]:
            self.tree.discard()
            entry["status"] = DISCARD
            return done(entry)
        self.tree.keep(entry["description"] or "attempt")
        entry["status"] = KEEP
        entry["commit"] = self.tree.head("ar/work")
        if self.measures is not None and res.get("measure"):
            self.measures.put(measure_key(self.card, self.tree.content(entry["commit"])),
                              res["measure"])
        self._maybe_claim(entry)
        return done(entry)

    def _maybe_claim(self, entry):
        m = self.card["metric"]
        try:
            res = self._measure(self.tree.standard, base_ref="ar/standard")
        except Exception as e:
            entry["claim"] = f"not measured against the standard: {e}"
            return
        v = verdict(res, m["direction"], self.card["min_improvement"])
        entry["vs_standard"] = {k: v[k] for k in ("improved", "gain_pct", "ci95_pct", "why")}
        if v["improved"] and self.on_claim:
            self.on_claim({"card": card_key(self.card), "base": self.tree.head("ar/standard"),
                           "head": self.tree.head("ar/work"),
                           "patch": self.tree.patch_over_standard(),
                           "explanation": "; ".join(self.tree.line_messages())[:2000],
                           "gain_pct": v["gain_pct"], "ci95_pct": v["ci95_pct"],
                           "constraints": res.get("constraints") or {},
                           "standard": res["standard"], "candidate": res["candidate"],
                           "paired": bool(res.get("paired")),
                           **({"scale": res["scale"]} if res.get("scale") else {}),
                           "env": res.get("env") or {}, "fingerprint": fingerprint(),
                           "verdict": v})

    def run(self, context_fn=None, pause_s=0, between=None):
        self.go()
        while not self.stopped():
            if between:
                between()
                if self.stopped():
                    break
            self.step(context_fn() if context_fn else None)
            if pause_s and not self.stopped():
                self._stop.wait(pause_s)
