import subprocess
import sys

import numpy as np
import pytest
from typer.testing import CliRunner

from bci_mcp.cli import app
from bci_mcp.recording.writer import save_recording

runner = CliRunner()


def _write_short_recording(path: str, seconds: float = 0.75, fs: float = 256.0) -> str:
    n = int(fs * seconds)
    t = np.arange(n, dtype=np.float32) / fs
    sig = 15.0 * np.sin(2 * np.pi * 10 * t) + 10.0 * np.sin(2 * np.pi * 20 * t)
    data = np.tile(sig, (4, 1))
    return save_recording(data, fs, ["ch1", "ch2", "ch3", "ch4"], path)


def test_record_and_play(tmp_path):
    path = str(tmp_path / "rec.npz")
    r1 = runner.invoke(app, ["record", "--device", "synthetic://?seed=1",
                             "--seconds", "0.8", "--out", path])
    assert r1.exit_code == 0
    r2 = runner.invoke(app, ["play", path, "--once"])
    assert r2.exit_code == 0
    assert "focus" in r2.stdout.lower()


def test_play_loop_flags(tmp_path, monkeypatch):
    rec = tmp_path / "rec.npz"
    _write_short_recording(str(rec))
    calls: list[tuple[str, bool]] = []
    monkeypatch.setattr(
        "bci_mcp.cli.stream", lambda device, once=False: calls.append((device, once))
    )

    r_default = runner.invoke(app, ["play", str(rec)])
    r_loop = runner.invoke(app, ["play", "--loop", str(rec)])
    r_no_loop = runner.invoke(app, ["play", "--no-loop", str(rec)])

    assert r_default.exit_code == 0
    assert r_loop.exit_code == 0
    assert r_no_loop.exit_code == 0
    resolved = rec.resolve()
    assert calls == [
        (f"playback://{resolved}?loop=false", False),
        (f"playback://{resolved}?loop=true", False),
        (f"playback://{resolved}?loop=false", False),
    ]


def test_play_exits_cleanly_at_eof(tmp_path):
    path = _write_short_recording(str(tmp_path / "short.npz"))
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "bci_mcp.cli", "play", path],
            capture_output=True,
            text=True,
            timeout=8,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("bci-mcp play did not exit after finite recording ended")
    assert proc.returncode == 0, proc.stderr
    assert "focus" in proc.stdout.lower()


def test_stream_playback_exits_cleanly_at_eof(tmp_path):
    path = _write_short_recording(str(tmp_path / "short.npz"))
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "bci_mcp.cli", "stream",
             "--device", f"playback://{path}?loop=false"],
            capture_output=True,
            text=True,
            timeout=8,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("bci-mcp stream did not exit after playback?loop=false ended")
    assert proc.returncode == 0, proc.stderr
    assert "focus" in proc.stdout.lower()
