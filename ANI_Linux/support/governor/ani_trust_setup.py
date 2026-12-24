#!/usr/bin/env python3
# ANI security layer v1, part 3 (SIGNING-V1.md, tasks 221b8995 / 316a27b4): make Podman itself refuse any ANI governor
# image that is not signed with ANI's release key, without changing how Podman treats any other image.
#
#   install  merge ONE scoped entry (sigstoreSigned + ANI's public key, for the ANI image path only) into the person's
#            policy.json, copy the public key next to it, and add registries.d/ani.yaml (use-sigstore-attachments).
#   check    exit 0 only when all of that is in place and the key matches; anything missing = exit 1 (fail closed)
#   remove   put everything back exactly as it was before the first install (for the uninstaller)
#
# Why merge: rootless Podman reads ~/.config/containers/policy.json INSTEAD of /etc/containers/policy.json when the
# user file exists, and ~/.config/containers/registries.d INSTEAD of /etc/containers/registries.d when that folder
# exists. Writing a fresh file or folder would silently replace the system rules, so install starts from whichever
# file Podman uses today, and when it has to create the user registries.d folder it copies the system one in first.
# Without the registries.d entry Podman never looks for signatures, so even a signed image is refused: fail closed.
#
# Stdlib only. Runs on the host python3, or (no python3 on the host) inside the digest-pinned governor base image with
# the config folder mounted at the same path. Never touches a policy file it cannot parse (exit 3, nothing changed).
# Usage: ani_trust_setup.py install --pubkey ani-release.pub | check [--pubkey K] | remove
#        common: [--scope REPO] [--config-dir ~/.config/containers] [--system-dir /etc/containers]
import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile

__version__ = "0.2.0"

DEFAULT_SCOPE = "ghcr.io/agentic-node-interface/ani-governor"
DEFAULT_POLICY = {"default": [{"type": "insecureAcceptAnything"}]}
STATE_NAME = "trust-state.json"


class PolicyError(Exception):
    """Something exists that we may not safely rewrite; nothing was changed."""


def _atomic_write(path, data, mode=0o644):
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".ani-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _parse_policy(text, path):
    try:
        obj = json.loads(text)
    except ValueError as e:
        raise PolicyError(f"{path} is not valid JSON ({e}); left unchanged") from e
    if not isinstance(obj, dict) or "default" not in obj:
        raise PolicyError(f"{path} has no 'default' entry; left unchanged")
    tr = obj.get("transports", {})
    if not isinstance(tr, dict) or not isinstance(tr.get("docker", {}), dict):
        raise PolicyError(f"{path}: 'transports' is not in the expected form; left unchanged")
    return obj


def _sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def paths(config_dir, system_dir):
    return {
        "policy": os.path.join(config_dir, "policy.json"),
        "regd_dir": os.path.join(config_dir, "registries.d"),
        "regd": os.path.join(config_dir, "registries.d", "ani.yaml"),
        "ani_dir": os.path.join(config_dir, "ani"),
        "key": os.path.join(config_dir, "ani", "ani-release.pub"),
        "state": os.path.join(config_dir, "ani", STATE_NAME),
        "sys_policy": os.path.join(system_dir, "policy.json"),
        "sys_regd_dir": os.path.join(system_dir, "registries.d"),
    }


def entry_for(key_path):
    return [{"type": "sigstoreSigned", "keyPath": key_path, "signedIdentity": {"type": "matchRepository"}}]


def regd_text(scope):
    return ("# Written by ANI (ani_trust_setup.py). Podman looks for sigstore signatures for ANI's images.\n"
            f"docker:\n  {scope}:\n    use-sigstore-attachments: true\n")


def _load_state(p):
    if os.path.exists(p["state"]):
        return json.loads(_read(p["state"]))
    return None


def install(config_dir, pubkey, scope=DEFAULT_SCOPE, system_dir="/etc/containers"):
    p = paths(config_dir, system_dir)
    key_text = _read(pubkey)
    if "-----BEGIN PUBLIC KEY-----" not in key_text:
        raise PolicyError(f"{pubkey} does not look like a PEM public key")

    # Read and validate everything BEFORE writing anything.
    user_text = _read(p["policy"]) if os.path.exists(p["policy"]) else None
    if user_text is not None:
        base = _parse_policy(user_text, p["policy"])
    elif os.path.exists(p["sys_policy"]):
        base = _parse_policy(_read(p["sys_policy"]), p["sys_policy"])
    else:
        base = json.loads(json.dumps(DEFAULT_POLICY))
    regd_existed = os.path.isdir(p["regd_dir"])
    if regd_existed:
        for name in sorted(os.listdir(p["regd_dir"])):
            f = os.path.join(p["regd_dir"], name)
            if name != "ani.yaml" and name.endswith((".yaml", ".yml")) and os.path.isfile(f) and scope in _read(f):
                # Podman refuses two files configuring the same namespace; do not break the person's setup.
                raise PolicyError(f"{f} already configures {scope}; left unchanged")

    state = _load_state(p)
    first = state is None
    if first:
        # What was there before the FIRST install, byte for byte, so remove can put it back exactly.
        old_entry = base.get("transports", {}).get("docker", {}).get(scope)
        state = {
            "prior_policy_text": user_text,
            "prior_scope_entry": old_entry,
            "regd_dir_created": not regd_existed,
            "prior_regd_text": _read(p["regd"]) if os.path.exists(p["regd"]) else None,
            "copied_system_regd": {},
        }

    if not regd_existed and os.path.isdir(p["sys_regd_dir"]):
        # Creating the user folder hides the system one, so bring the system files along unchanged.
        for name in sorted(os.listdir(p["sys_regd_dir"])):
            src = os.path.join(p["sys_regd_dir"], name)
            if name != "ani.yaml" and name.endswith((".yaml", ".yml")) and os.path.isfile(src):
                os.makedirs(p["regd_dir"], exist_ok=True)
                dst = os.path.join(p["regd_dir"], name)
                shutil.copyfile(src, dst)
                state["copied_system_regd"][name] = _sha256(dst)

    base.setdefault("transports", {}).setdefault("docker", {})[scope] = entry_for(p["key"])
    new_policy = json.dumps(base, indent=2) + "\n"
    _atomic_write(p["key"], key_text)
    _atomic_write(p["regd"], regd_text(scope))
    _atomic_write(p["policy"], new_policy)
    state.update(scope=scope, version=__version__, key_sha256=_sha256(p["key"]),
                 installed_policy_sha256=_sha256_text(new_policy), installed_regd_sha256=_sha256(p["regd"]))
    _atomic_write(p["state"], json.dumps(state, indent=2) + "\n", mode=0o600)
    return p


def check(config_dir, scope=DEFAULT_SCOPE, pubkey=None, system_dir="/etc/containers"):
    """Return a list of problems; empty means ANI's signature rule is in force."""
    p = paths(config_dir, system_dir)
    if not os.path.exists(p["policy"]):
        return [f"{p['policy']} missing: Podman uses the system policy, ANI images are not checked"]
    try:
        pol = _parse_policy(_read(p["policy"]), p["policy"])
    except PolicyError as e:
        return [str(e)]
    problems = []
    if pol.get("transports", {}).get("docker", {}).get(scope) != entry_for(p["key"]):
        problems.append(f"policy entry for {scope} missing or changed")
    if not os.path.exists(p["key"]):
        problems.append(f"{p['key']} missing")
    elif "-----BEGIN PUBLIC KEY-----" not in _read(p["key"]):
        problems.append(f"{p['key']} is not a public key")
    elif pubkey and _sha256(p["key"]) != _sha256(pubkey):
        problems.append("installed public key differs from the release key")
    if not os.path.exists(p["regd"]):
        problems.append(f"{p['regd']} missing: Podman will not look for signatures (signed images refused)")
    elif _read(p["regd"]) != regd_text(scope):
        problems.append(f"{p['regd']} changed: Podman may not look for ANI's signatures")
    return problems


def remove(config_dir, scope=DEFAULT_SCOPE, system_dir="/etc/containers"):
    p = paths(config_dir, system_dir)
    state = _load_state(p)
    if state is None:
        return  # never installed here (or already removed): nothing of ours to take out
    scope = state.get("scope", scope)
    if os.path.exists(p["policy"]):
        text = _read(p["policy"])
        if _sha256_text(text) == state.get("installed_policy_sha256"):
            # Untouched since install: put back the exact bytes that were there (or no file at all).
            if state["prior_policy_text"] is None:
                os.unlink(p["policy"])
            else:
                _atomic_write(p["policy"], state["prior_policy_text"])
        else:
            # The person changed it since: take out only our entry, keep their changes.
            pol = _parse_policy(text, p["policy"])
            docker = pol.setdefault("transports", {}).setdefault("docker", {})
            if state.get("prior_scope_entry") is not None:
                docker[scope] = state["prior_scope_entry"]
            else:
                docker.pop(scope, None)
                if not docker:
                    pol["transports"].pop("docker")
                if not pol["transports"]:
                    pol.pop("transports")
            _atomic_write(p["policy"], json.dumps(pol, indent=2) + "\n")
    elif state["prior_policy_text"] is not None:
        _atomic_write(p["policy"], state["prior_policy_text"])
    # registries.d: our file back to what it was, system copies out (unless edited), the folder out if we made it.
    if state.get("prior_regd_text") is not None:
        _atomic_write(p["regd"], state["prior_regd_text"])
    elif os.path.exists(p["regd"]):
        os.unlink(p["regd"])
    for name, digest in state.get("copied_system_regd", {}).items():
        f = os.path.join(p["regd_dir"], name)
        if os.path.exists(f) and _sha256(f) == digest:
            os.unlink(f)
    if state.get("regd_dir_created") and os.path.isdir(p["regd_dir"]) and not os.listdir(p["regd_dir"]):
        os.rmdir(p["regd_dir"])
    for f in (p["key"], p["state"]):
        if os.path.exists(f):
            os.unlink(f)
    if os.path.isdir(p["ani_dir"]) and not os.listdir(p["ani_dir"]):
        os.rmdir(p["ani_dir"])


def main(argv=None):
    ap = argparse.ArgumentParser(description="ANI: require ANI's signature on ANI images (Podman policy).")
    ap.add_argument("action", choices=["install", "check", "remove"])
    ap.add_argument("--pubkey")
    ap.add_argument("--scope", default=DEFAULT_SCOPE)
    ap.add_argument("--config-dir", default=os.path.expanduser("~/.config/containers"))
    ap.add_argument("--system-dir", default="/etc/containers")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    try:
        if a.action == "install":
            if not a.pubkey:
                ap.error("install needs --pubkey")
            install(a.config_dir, a.pubkey, a.scope, a.system_dir)
            print(f"ANI images ({a.scope}) now need ANI's signature; other images are unchanged.")
            return 0
        if a.action == "check":
            probs = check(a.config_dir, a.scope, a.pubkey, a.system_dir)
            for x in probs:
                print("PROBLEM:", x)
            print("ANI signature rule in force." if not probs else "ANI signature rule NOT in force.")
            return 0 if not probs else 1
        remove(a.config_dir, a.scope, a.system_dir)
        print("ANI signature rule removed.")
        return 0
    except PolicyError as e:
        print("Nothing changed:", e, file=sys.stderr)
        return 3
    except OSError as e:
        print("ANI's signature rule could not be set up or removed:", e, file=sys.stderr)
        return 4


if __name__ == "__main__":
    sys.exit(main())
