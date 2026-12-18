#!/usr/bin/env python3
"""Tests for ani_trust_setup.py (SIGNING-V1.md, task 316a27b4): the scoped Podman signature rule merges into the
person's containers config without changing anything else, fails closed, and uninstall puts back the exact bytes.
Never touches the real ~/.config/containers: every test uses its own temporary config and "system" folders.
    python3 ANI_Linux/support/governor/tests/test_trust_setup.py
The end-to-end check with a real registry, cosign and Podman is test_trust_e2e.py (opt-in, ANI_TRUST_E2E=1).
"""
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import ani_trust_setup as T  # noqa: E402

SCOPE = T.DEFAULT_SCOPE
PEM = "-----BEGIN PUBLIC KEY-----\nMFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEtest\n-----END PUBLIC KEY-----\n"
SYSTEM = {"default": [{"type": "insecureAcceptAnything"}],
          "transports": {"docker-daemon": {"": [{"type": "insecureAcceptAnything"}]}}}
SYS_REGD = "docker:\n  registry.example.com:\n    lookaside: https://sigs.example.com\n"


def env(system_regd=False):
    t = tempfile.mkdtemp(prefix="ani-trust-")
    atexit.register(shutil.rmtree, t, True)
    cfg, sysd = os.path.join(t, "user"), os.path.join(t, "etc")
    os.makedirs(sysd)
    with open(os.path.join(sysd, "policy.json"), "w", encoding="utf-8") as f:
        json.dump(SYSTEM, f)
    if system_regd:
        os.makedirs(os.path.join(sysd, "registries.d"))
        with open(os.path.join(sysd, "registries.d", "default.yaml"), "w", encoding="utf-8") as f:
            f.write(SYS_REGD)
    key = os.path.join(t, "ani.pub")
    with open(key, "w", encoding="utf-8") as f:
        f.write(PEM)
    return cfg, sysd, key


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def policy(cfg):
    return json.loads(read(os.path.join(cfg, "policy.json")))


def snapshot(d):
    out = {}
    for root, _, files in os.walk(d):
        for n in files:
            out[os.path.relpath(os.path.join(root, n), d)] = read(os.path.join(root, n))
    return out


def test_install_from_system_policy_keeps_system_rules():
    cfg, sysd, key = env()
    T.install(cfg, key, SCOPE, sysd)
    pol = policy(cfg)
    assert pol["default"] == SYSTEM["default"]
    assert pol["transports"]["docker-daemon"] == SYSTEM["transports"]["docker-daemon"]
    ent = pol["transports"]["docker"][SCOPE][0]
    assert ent["type"] == "sigstoreSigned" and ent["signedIdentity"] == {"type": "matchRepository"}
    assert read(ent["keyPath"]) == PEM
    assert list(pol["transports"]["docker"]) == [SCOPE]   # scoped to the one repository, nothing wider
    assert T.check(cfg, SCOPE, key, sysd) == []


def test_existing_user_policy_kept_and_restored_byte_for_byte():
    cfg, sysd, key = env()
    mine = ('{ "default": [{"type": "reject"}],\n  "transports": {"docker": {"quay.io/me/app": '
            '[{"type": "insecureAcceptAnything"}]}} }\n')
    write(os.path.join(cfg, "policy.json"), mine)
    T.install(cfg, key, SCOPE, sysd)
    pol = policy(cfg)
    assert pol["default"] == [{"type": "reject"}]
    assert pol["transports"]["docker"]["quay.io/me/app"] == [{"type": "insecureAcceptAnything"}]
    assert SCOPE in pol["transports"]["docker"]
    T.remove(cfg, SCOPE, sysd)
    assert read(os.path.join(cfg, "policy.json")) == mine   # exact bytes, spacing included
    assert snapshot(cfg) == {"policy.json": mine}


def test_install_twice_then_remove_leaves_nothing():
    cfg, sysd, key = env()
    T.install(cfg, key, SCOPE, sysd)
    first = policy(cfg)
    T.install(cfg, key, SCOPE, sysd)  # a second install must not forget the user file was not there before
    assert policy(cfg) == first
    T.remove(cfg, SCOPE, sysd)
    assert not os.path.exists(cfg) or snapshot(cfg) == {} and not os.listdir(cfg)


def test_remove_keeps_rules_the_person_added_after_install():
    cfg, sysd, key = env()
    T.install(cfg, key, SCOPE, sysd)
    pol = policy(cfg)
    pol["transports"]["docker"]["quay.io/later/app"] = [{"type": "reject"}]
    write(os.path.join(cfg, "policy.json"), json.dumps(pol))
    T.remove(cfg, SCOPE, sysd)
    left = policy(cfg)
    assert SCOPE not in left["transports"]["docker"]
    assert left["transports"]["docker"]["quay.io/later/app"] == [{"type": "reject"}]


def test_a_prior_entry_for_the_same_repository_comes_back():
    cfg, sysd, key = env()
    before = {"default": [{"type": "insecureAcceptAnything"}],
              "transports": {"docker": {SCOPE: [{"type": "reject"}]}}}
    write(os.path.join(cfg, "policy.json"), json.dumps(before))
    T.install(cfg, key, SCOPE, sysd)
    pol = policy(cfg)
    pol["default"] = [{"type": "reject"}]           # the person edits something else meanwhile
    write(os.path.join(cfg, "policy.json"), json.dumps(pol))
    T.remove(cfg, SCOPE, sysd)
    left = policy(cfg)
    assert left["transports"]["docker"][SCOPE] == [{"type": "reject"}] and left["default"] == [{"type": "reject"}]


def test_system_registries_d_is_copied_in_and_taken_out_again():
    # Creating ~/.config/containers/registries.d hides /etc/containers/registries.d: the system files must come along.
    cfg, sysd, key = env(system_regd=True)
    T.install(cfg, key, SCOPE, sysd)
    assert read(os.path.join(cfg, "registries.d", "default.yaml")) == SYS_REGD
    assert "use-sigstore-attachments: true" in read(os.path.join(cfg, "registries.d", "ani.yaml"))
    T.remove(cfg, SCOPE, sysd)
    assert not os.path.exists(os.path.join(cfg, "registries.d"))


def test_existing_user_registries_d_untouched_apart_from_ani_yaml():
    cfg, sysd, key = env(system_regd=True)
    mine = "docker:\n  quay.io/me:\n    lookaside: https://me.example\n"
    write(os.path.join(cfg, "registries.d", "mine.yaml"), mine)
    write(os.path.join(cfg, "registries.d", "ani.yaml"), "# someone else's ani.yaml\n")
    before = snapshot(cfg)
    T.install(cfg, key, SCOPE, sysd)
    assert not os.path.exists(os.path.join(cfg, "registries.d", "default.yaml"))  # the user folder already wins
    T.remove(cfg, SCOPE, sysd)
    assert snapshot(cfg) == before


def test_another_file_configuring_our_repository_is_refused_unchanged():
    cfg, sysd, key = env()
    write(os.path.join(cfg, "registries.d", "x.yaml"), f"docker:\n  {SCOPE}:\n    lookaside: https://x\n")
    before = snapshot(cfg)
    assert T.main(["install", "--pubkey", key, "--config-dir", cfg, "--system-dir", sysd]) == 3
    assert snapshot(cfg) == before


def test_corrupt_user_policy_left_untouched():
    cfg, sysd, key = env()
    bad = '{"default": [ broken'
    write(os.path.join(cfg, "policy.json"), bad)
    assert T.main(["install", "--pubkey", key, "--config-dir", cfg, "--system-dir", sysd]) == 3
    assert snapshot(cfg) == {"policy.json": bad}


def test_not_a_pem_key_refused():
    cfg, sysd, _ = env()
    junk = os.path.join(sysd, "junk.pub")
    write(junk, "hello")
    assert T.main(["install", "--pubkey", junk, "--config-dir", cfg, "--system-dir", sysd]) == 3
    assert not os.path.exists(cfg)


def test_check_fails_closed_on_each_missing_piece():
    cfg, sysd, key = env()
    assert T.main(["check", "--config-dir", cfg, "--system-dir", sysd]) == 1   # nothing installed
    T.install(cfg, key, SCOPE, sysd)
    assert T.main(["check", "--pubkey", key, "--config-dir", cfg, "--system-dir", sysd]) == 0
    regd = os.path.join(cfg, "registries.d", "ani.yaml")
    os.rename(regd, regd + ".off")
    probs = T.check(cfg, SCOPE, key, sysd)
    assert len(probs) == 1 and "registries.d" in probs[0]
    assert T.main(["check", "--pubkey", key, "--config-dir", cfg, "--system-dir", sysd]) == 1
    write(regd, "docker:\n  other.example/x:\n    use-sigstore-attachments: true\n")
    assert any("changed" in x for x in T.check(cfg, SCOPE, key, sysd))
    os.rename(regd + ".off", regd)
    other = os.path.join(sysd, "other.pub")
    write(other, PEM.replace("test", "else"))
    assert any("differs" in x for x in T.check(cfg, SCOPE, other, sysd))
    os.unlink(os.path.join(cfg, "ani", "ani-release.pub"))
    assert any("missing" in x for x in T.check(cfg, SCOPE, key, sysd))


def test_no_system_policy_falls_back_to_the_podman_default():
    cfg, sysd, key = env()
    os.unlink(os.path.join(sysd, "policy.json"))
    T.install(cfg, key, SCOPE, sysd)
    assert policy(cfg)["default"] == [{"type": "insecureAcceptAnything"}]
    T.remove(cfg, SCOPE, sysd)
    assert not os.path.exists(os.path.join(cfg, "policy.json"))


def test_remove_without_install_changes_nothing():
    cfg, sysd, _ = env()
    mine = '{"default": [{"type": "reject"}]}'
    write(os.path.join(cfg, "policy.json"), mine)
    assert T.main(["remove", "--config-dir", cfg, "--system-dir", sysd]) == 0
    assert snapshot(cfg) == {"policy.json": mine}


def test_podman_parses_the_merged_policy():
    if shutil.which("podman") is None:
        print("     (podman not installed: skipped)")
        return
    cfg, sysd, key = env()
    T.install(cfg, key, SCOPE, sysd)
    out = subprocess.run(["podman", "image", "trust", "show", "--raw", "--policypath",
                          os.path.join(cfg, "policy.json")], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    # The same test upgrade.sh uses to decide whether this computer checks ANI's signature.
    assert f'"{SCOPE}":[{{"type":"sigstoreSigned"' in "".join(out.stdout.split())


if __name__ == "__main__":
    passed = failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                passed += 1
                print("ok   " + name)
            except Exception as exc:          # noqa: BLE001
                failed += 1
                print("FAIL %s   %r" % (name, exc))
    print("\n%d passed, %d failed" % (passed, failed))
    sys.exit(1 if failed else 0)
