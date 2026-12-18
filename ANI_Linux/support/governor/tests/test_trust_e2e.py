#!/usr/bin/env python3
"""End to end: Podman, with ANI's scoped signature rule from ani_trust_setup.py, accepts an image signed with the right
cosign key and refuses an unsigned one, one signed with another key, and the right one when registries.d/ani.yaml is
missing (fail closed). Opt-in (it pulls a registry image and needs cosign and Podman):
    ANI_TRUST_E2E=1 python3 ANI_Linux/support/governor/tests/test_trust_e2e.py
Everything is throwaway: a cosign key pair made in a temp folder, a local registry container with a random name
(removed after), and a separate Podman HOME, storage and config for the checked pulls. The real
~/.config/containers is never read or written; nothing is uploaded to a transparency log (--tlog-upload=false).
"""
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(os.path.dirname(HERE), "ani_trust_setup.py")
BASE = "docker.io/library/alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc"
REGISTRY_IMAGE = "docker.io/library/registry:2"


def sh(cmd, env=None, ok=True, **kw):
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=600, **kw)
    if ok and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} -> {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r


def main():
    if os.environ.get("ANI_TRUST_E2E") != "1":
        print("skipped: set ANI_TRUST_E2E=1 (needs podman, cosign and a registry image)")
        return 0
    for tool in ("podman", "cosign"):
        if shutil.which(tool) is None:
            print(f"skipped: {tool} not installed")
            return 0
    t = tempfile.mkdtemp(prefix="ani-trust-e2e-")
    name = "ani-trust-e2e-" + secrets.token_hex(4)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    repo = f"127.0.0.1:{port}/ani-governor"
    home = os.path.join(t, "home")
    cfg = os.path.join(home, ".config", "containers")
    os.makedirs(home)
    with open(os.path.join(t, "storage.conf"), "w", encoding="utf-8") as f:
        f.write(f'[storage]\ndriver = "overlay"\ngraphroot = "{t}/graph"\nrunroot = "{t}/run"\n')
    with open(os.path.join(t, "containers.conf"), "w", encoding="utf-8") as f:
        f.write(f'[engine]\ntmp_dir = "{t}/libpod-tmp"\n')
    iso = {"PATH": os.environ["PATH"], "HOME": home, "CONTAINERS_STORAGE_CONF": os.path.join(t, "storage.conf"),
           "CONTAINERS_CONF": os.path.join(t, "containers.conf")}
    if os.environ.get("XDG_RUNTIME_DIR"):
        iso["XDG_RUNTIME_DIR"] = os.environ["XDG_RUNTIME_DIR"]
    built = []
    had_registry = sh(["podman", "image", "exists", REGISTRY_IMAGE], ok=False).returncode == 0
    results = []

    def check(label, cond, detail=""):
        results.append(cond)
        print(("ok   " if cond else "FAIL ") + label + ("" if cond else "\n     " + detail.strip()[-400:]))
        if os.environ.get("ANI_TRUST_E2E_VERBOSE") and detail.strip():
            print("     " + detail.strip().splitlines()[-1][-300:])

    def pull(ref):
        return sh(["podman", "pull", "-q", "--tls-verify=false", ref], env=iso, ok=False)

    try:
        sh(["podman", "run", "-d", "--rm", "--name", name, "-p", f"127.0.0.1:{port}:5000", REGISTRY_IMAGE])
        for _ in range(50):
            if sh(["curl", "-sf", f"http://127.0.0.1:{port}/v2/"], ok=False).returncode == 0:
                break
            time.sleep(0.2)
        digests = {}
        for tag in ("signed", "unsigned", "wrongkey"):
            ctx = os.path.join(t, "ctx-" + tag)
            os.makedirs(ctx)
            with open(os.path.join(ctx, "Containerfile"), "w", encoding="utf-8") as f:
                f.write(f"FROM {BASE}\nLABEL ani.test={tag}-{secrets.token_hex(4)}\n")
            ref = f"{repo}:{tag}"
            sh(["podman", "build", "-q", "-t", ref, ctx])
            built.append(ref)
            dfile = os.path.join(t, tag + ".digest")
            sh(["podman", "push", "-q", "--tls-verify=false", "--digestfile", dfile, ref])
            with open(dfile, encoding="utf-8") as f:
                digests[tag] = f"{repo}@{f.read().strip()}"
        keys = {}
        for k in ("right", "wrong"):
            d = os.path.join(t, k)
            os.makedirs(d)
            sh(["cosign", "generate-key-pair"], env={**os.environ, "COSIGN_PASSWORD": ""}, cwd=d)
            keys[k] = d
        for tag, k in (("signed", "right"), ("wrongkey", "wrong")):
            sh(["cosign", "sign", "--yes", "--recursive", "--tlog-upload=false", "--allow-http-registry",
                "--allow-insecure-registry", "--key", os.path.join(keys[k], "cosign.key"), digests[tag]],
               env={**os.environ, "COSIGN_PASSWORD": ""})
        pub = os.path.join(keys["right"], "cosign.pub")

        sh([sys.executable, TOOL, "install", "--pubkey", pub, "--scope", repo, "--config-dir", cfg])
        r = sh([sys.executable, TOOL, "check", "--pubkey", pub, "--scope", repo, "--config-dir", cfg], ok=False)
        check("ani_trust_setup.py install, then check: the rule is in force", r.returncode == 0, r.stdout)
        r = pull(digests["signed"])
        check("signed with ANI's key: accepted", r.returncode == 0, r.stderr)
        r = pull(digests["unsigned"])
        check("unsigned image under ANI's path: refused", r.returncode != 0 and "signature" in r.stderr, r.stderr)
        r = pull(digests["wrongkey"])
        check("signed with another key: refused", r.returncode != 0 and "signature" in r.stderr, r.stderr)
        regd = os.path.join(cfg, "registries.d", "ani.yaml")
        os.rename(regd, regd + ".off")
        sh(["podman", "rmi", "-f", digests["signed"]], env=iso, ok=False)
        r = pull(digests["signed"])
        check("registries.d entry missing: even the signed image is refused (fails closed)",
              r.returncode != 0 and "signature" in r.stderr, r.stderr)
        r = sh([sys.executable, TOOL, "check", "--scope", repo, "--config-dir", cfg], ok=False)
        check("check reports the missing registries.d entry (exit 1)", r.returncode == 1 and "registries.d" in r.stdout)
        os.rename(regd + ".off", regd)
        r = pull(f"{BASE}")
        check("an image outside ANI's path is untouched by the rule (alpine, unsigned): accepted", r.returncode == 0,
              r.stderr)
        sh([sys.executable, TOOL, "remove", "--scope", repo, "--config-dir", cfg])
        left = [os.path.join(dp, f) for dp, _, fs in os.walk(cfg) for f in fs]
        check("remove: nothing of ANI's left in the (new) user config", left == [], str(left))
        r = pull(digests["unsigned"])
        check("after remove, Podman is back to the system policy (the unsigned image pulls)", r.returncode == 0,
              r.stderr)
    finally:
        sh(["podman", "rm", "-f", name], ok=False)
        for ref in built:
            sh(["podman", "rmi", "-f", ref], ok=False)
        if not had_registry:
            sh(["podman", "rmi", REGISTRY_IMAGE], ok=False)
        sh(["podman", "unshare", "rm", "-rf", os.path.join(t, "graph"), os.path.join(t, "run")], env=iso, ok=False)
        shutil.rmtree(t, ignore_errors=True)
    print(f"\n{sum(results)} passed, {len(results) - sum(results)} failed")
    return 0 if results and all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
