import time

import numpy as np

from bci_mcp.core.registry import create_device
from bci_mcp.devices.playback import PlaybackDevice
from bci_mcp.devices.synthetic import SyntheticDevice
from bci_mcp.pipeline import Pipeline
from bci_mcp.recording.reader import Recording
from bci_mcp.recording.writer import save_recording


def test_playback_replays_recording():
    data = np.arange(20, dtype=np.float32).reshape(1, 20)
    rec = Recording(data=data, sample_rate=100.0, channel_names=["ch1"])
    dev = PlaybackDevice(rec, chunk_samples=5)
    dev.connect()
    dev.start()
    collected = []
    for _ in range(20):
        c = dev.read()
        if c is not None:
            collected.append(c.data)
        else:
            break
        time.sleep(0.01)
    dev.stop()
    dev.disconnect()
    out = np.concatenate(collected, axis=1)
    assert np.allclose(out, data)


def test_record_then_playback_via_pipeline(tmp_path):
    path = str(tmp_path / "session.npz")
    p = Pipeline("synthetic://?seed=1")
    p.start()
    time.sleep(0.5)
    out = p.record(seconds=0.5, path=path)
    p.stop()
    assert out == path

    dev = create_device(f"playback://{path}")
    assert isinstance(dev, PlaybackDevice)
    assert dev.info.channel_count == 4


def test_playback_ended_non_looping():
    data = np.arange(20, dtype=np.float32).reshape(1, 20)
    rec = Recording(data=data, sample_rate=100.0, channel_names=["ch1"])
    dev = PlaybackDevice(rec, chunk_samples=5, loop=False)
    dev.connect()
    dev.start()
    assert not dev.ended

    for _ in range(3):
        chunk = dev.read()
        assert chunk is not None
        assert not dev.ended

    last_chunk = dev.read()
    assert last_chunk is not None
    assert dev.ended
    assert dev.read() is None
    assert dev.ended

    # Restarting resets position and ended state.
    dev.start()
    assert not dev.ended
    dev.stop()
    dev.disconnect()


def test_playback_ended_looping_stays_false():
    data = np.arange(20, dtype=np.float32).reshape(1, 20)
    rec = Recording(data=data, sample_rate=100.0, channel_names=["ch1"])
    dev = PlaybackDevice(rec, chunk_samples=5, loop=True)
    dev.connect()
    dev.start()
    for _ in range(10):  # 2.5 loops across wrap-around
        chunk = dev.read()
        assert chunk is not None
        assert not dev.ended
    dev.stop()
    dev.disconnect()


def test_synthetic_device_ended_default_false():
    assert SyntheticDevice(seed=1).ended is False


def test_pipeline_ended_on_finite_playback(tmp_path):
    fs = 256.0
    n = 192  # 0.75 s (> 0.5 s minimum analysis window)
    t = np.arange(n, dtype=np.float32) / fs
    sig = 15.0 * np.sin(2 * np.pi * 10 * t) + 10.0 * np.sin(2 * np.pi * 20 * t)
    data = np.tile(sig, (4, 1))
    path = save_recording(data, fs, ["ch1", "ch2", "ch3", "ch4"], str(tmp_path / "short.npz"))

    p = Pipeline(f"playback://{path}?loop=false")
    p.start()
    try:
        deadline = time.monotonic() + 5.0
        while not p.ended and time.monotonic() < deadline:
            time.sleep(0.05)
        assert p.ended
        assert p.stream.ended
        assert p.current_state() is not None
    finally:
        p.stop()
