"""Offline guardrails for the optional voice service. No SIP, Docker or billing access."""

import hashlib
import json
import struct
import wave
from pathlib import Path

BASE = Path(__file__).resolve().parents[2] / "network"
SERVICE = BASE / "voice/announcements"
PROMPTS = BASE / "voice-prompts/en"
CLIPS = {"airtime", "busy", "invalid", "minute", "network", "no_answer", "unreachable"}


def test_english_catalogue_and_format() -> None:
    inventory = json.loads((PROMPTS / "transcripts.json").read_text())
    assert set(inventory) == CLIPS == {p.stem for p in PROMPTS.glob("*.wav")}
    for name, text in inventory.items():
        assert text.endswith(".") and 3 < len(text.split()) < 20
        path = PROMPTS / (name + ".wav")
        assert not path.is_symlink()
        with wave.open(str(path)) as audio:
            assert audio.getparams()[:3] == (1, 2, 16000)
            assert audio.getcomptype() == "NONE"
            n = audio.getnframes()
            assert 16000 < n < 6.5 * 16000 and n % 320 == 0
            frames = audio.readframes(n)
            assert len(frames) == 2 * n
            samples = struct.unpack(f"<{n}h", frames)
            assert 10000 < max(map(abs, samples)) < 32767
            # Leave a little quiet time for both ends of the speech.
            assert max(map(abs, samples[:800] + samples[-800:])) < 1500


def test_package_checksums_cover_every_recording_and_script() -> None:
    entries = [line.split() for line in (PROMPTS / "SHA256SUMS").read_text().splitlines()]
    assert {p for _, p in entries} == {"en/transcripts.json"} | {f"en/{n}.wav" for n in CLIPS}
    for digest, relative in entries:
        assert hashlib.sha256((PROMPTS.parent / relative).read_bytes()).hexdigest() == digest


def test_no_production_enablement() -> None:
    route = (SERVICE / "announcements.cfg").read_text()
    assert "#!ifndef RATEL_ANNOUNCEMENTS\n    return;" in route
    assert "t_is_canceled()" in route
    for cfg in (BASE / "voice/stack").rglob("*.cfg"):
        body = cfg.read_text()
        assert "#!define RATEL_ANNOUNCEMENTS" not in body
    qa = (SERVICE / "qa/run.sh").read_text()
    assert "--network none" in qa and "--cap-drop ALL" in qa and "--pull=never" in qa
    assert "--network host" not in qa and "--privileged" not in qa
    assert "RATEL_QA_VOICE_IP:?" in qa


def test_deployment_defaults_and_failure_only() -> None:
    cfg = (SERVICE / "ims.cfg").read_text()
    assert "#!define RATEL_ANN_START 0" in cfg
    assert "RATEL_ANN_TEST_AIRTIME" not in cfg
    compose = (SERVICE / "compose.yaml").read_text()
    assert "RATEL_VOICE_MODE: failure-only" in compose
    assert "CALL_CHARGING_FROM" not in compose
    assert "ports:" not in compose and "network_mode: host" not in compose
    assert "cap_drop: [ALL]" in compose and "read_only: true" in compose
    stack = (BASE / "voice/stack/scscf/kamailio_scscf.cfg").read_text()
    assert 'import_file "/mnt/scscf/ratel-ann-enable.cfg"' in stack
    assert 'if ($si == RATEL_ANN_PCSCF && is_method("INVITE"))' in stack
    assert "route(ANN_AIRTIME)" not in stack


def test_production_profile_offline() -> None:
    # A separate interpreter avoids leaking generic module names into other tests.
    import subprocess
    import sys

    subprocess.run(
        [sys.executable, "-B", "qa/profile.py"],
        cwd=SERVICE,
        check=True,
    )
