import numpy as np
import pytest
from scipy.integrate import trapezoid
from scipy.signal import welch

from bci_mcp.dsp.bands import BANDS, band_powers, relative_band_powers
from bci_mcp.dsp.metrics import raw_metrics


def test_alpha_sine_peaks_in_alpha_band():
    fs, n = 256.0, 1024
    t = np.arange(n) / fs
    data = np.tile(np.sin(2 * np.pi * 10 * t), (2, 1))  # 10 Hz = alpha
    bp = band_powers(data, fs)
    assert set(bp) == set(BANDS)
    assert bp["alpha"] == max(bp.values())


def test_relative_sums_to_one():
    fs, n = 256.0, 1024
    t = np.arange(n) / fs
    data = np.tile(np.sin(2 * np.pi * 10 * t) + np.sin(2 * np.pi * 20 * t), (1, 1))
    rel = relative_band_powers(band_powers(data, fs))
    assert abs(sum(rel.values()) - 1.0) < 1e-6


def test_narrow_band_single_bin_not_silently_zero():
    # At coarse resolution (nperseg=64 -> df=4 Hz) a narrow band can span at most
    # one interior bin. Integration over exact [lo, hi] must still report power
    # rather than returning 0.
    fs, n = 256.0, 256
    t = np.arange(n) / fs
    data = np.sin(2 * np.pi * 5 * t).reshape(1, n)  # 5 Hz -> theta band
    bp = band_powers(data, fs, nperseg=64)
    assert bp["theta"] > 0.0


@pytest.mark.parametrize("fs", [160.0, 250.0, 256.0])
def test_contiguous_bands_match_closed_scipy_trapezoid_and_conserve_total(fs):
    rng = np.random.default_rng(0)
    n = int(2 * fs)
    data = rng.normal(0.0, 20.0, (4, n))
    bp = band_powers(data, fs)

    nperseg = int(fs)
    freqs, psd = welch(data, fs=fs, nperseg=nperseg, noverlap=nperseg // 2)
    # Closed-interval trapezoid over [lo, hi] shares interior boundary bins (0.5 each)
    # so contiguous bands partition [1, 45] Hz without gaps or double counting.
    for band, (lo, hi) in BANDS.items():
        mask = (freqs >= lo) & (freqs <= hi)
        expected = float(np.mean(trapezoid(psd[:, mask], freqs[mask], axis=-1)))
        assert bp[band] == pytest.approx(expected, rel=1e-12)

    full_mask = (freqs >= 1.0) & (freqs <= 45.0)
    expected_total = float(np.mean(trapezoid(psd[:, full_mask], freqs[full_mask], axis=-1)))
    assert sum(bp.values()) == pytest.approx(expected_total, rel=1e-12)


@pytest.mark.parametrize(
    ("freq", "lower_band", "upper_band"),
    [
        (4.0, "delta", "theta"),
        (8.0, "theta", "alpha"),
        (13.0, "alpha", "beta"),
        (30.0, "beta", "gamma"),
    ],
)
def test_band_boundary_sinusoid_splits_evenly_and_preserves_parseval_power(
    freq, lower_band, upper_band
):
    # A 10 uV sinusoid has analytical variance A^2 / 2 = 50 uV^2.
    fs = 256.0
    t = np.arange(512) / fs
    data = (10.0 * np.sin(2 * np.pi * freq * t)).reshape(1, -1)
    bp = band_powers(data, fs)
    assert sum(bp.values()) == pytest.approx(50.0, rel=1e-2)
    assert bp[lower_band] == pytest.approx(25.0, rel=1e-2)
    assert bp[upper_band] == pytest.approx(25.0, rel=1e-2)


@pytest.mark.parametrize("freq", [3.5, 7.5, 12.5, 29.5])
def test_upper_subinterval_sinusoid_preserves_parseval_power(freq):
    fs = 256.0
    t = np.arange(512) / fs
    data = (10.0 * np.sin(2 * np.pi * freq * t)).reshape(1, -1)
    bp = band_powers(data, fs)
    assert sum(bp.values()) == pytest.approx(50.0, rel=1e-2)


def test_white_noise_band_powers_and_ratios_unbiased():
    # Unit-variance white noise has flat one-sided PSD = 1 / (fs / 2), so true power
    # in [lo, hi] is (hi - lo) / (fs / 2).
    fs = 256.0
    rng = np.random.default_rng(42)
    data = rng.normal(0.0, 1.0, (1, int(fs * 200)))
    bp = band_powers(data, fs, nperseg=256)
    expected_bp = {band: (hi - lo) / (fs / 2.0) for band, (lo, hi) in BANDS.items()}
    for band, expected in expected_bp.items():
        assert bp[band] == pytest.approx(expected, rel=0.08)

    got_metrics = raw_metrics(bp)
    expected_metrics = raw_metrics(expected_bp)
    for name in ("focus", "calm", "attention"):
        assert got_metrics[name] == pytest.approx(expected_metrics[name], rel=0.08)


@pytest.mark.parametrize(("n", "nperseg"), [(192, None), (256, 64)])
def test_non_integer_frequency_grid_conserves_total_power(n, nperseg):
    fs = 256.0
    rng = np.random.default_rng(7)
    data = rng.normal(0.0, 20.0, (2, n))
    bp = band_powers(data, fs, nperseg=nperseg)

    seg = n if nperseg is None else nperseg
    freqs, psd = welch(data, fs=fs, nperseg=seg, noverlap=seg // 2)
    mean_psd = np.mean(psd, axis=0)
    interior = (freqs > 1.0) & (freqs < 45.0)
    f_all = np.concatenate(([1.0], freqs[interior], [45.0]))
    expected_total = float(trapezoid(np.interp(f_all, freqs, mean_psd), f_all))
    assert sum(bp.values()) == pytest.approx(expected_total, rel=1e-12)
    assert bp["delta"] > 0.0


def test_nyquist_clamp_and_degenerate_single_sample():
    # fs=50 Hz -> Nyquist=25 Hz: gamma [30, 45] is above Nyquist, beta clips at 25 Hz.
    fs = 50.0
    t = np.arange(100) / fs
    data = (10.0 * np.sin(2 * np.pi * 20 * t)).reshape(1, -1)
    bp = band_powers(data, fs)
    assert bp["gamma"] == 0.0
    assert bp["beta"] == pytest.approx(50.0, rel=1e-2)

    tiny = band_powers(np.array([[1.0]]), fs=256.0)
    assert all(v == 0.0 for v in tiny.values())
