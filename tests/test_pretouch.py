"""Tests on made-up skin, so they need no photos and no models."""
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
import tifffile
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pretouch as P

SIZE = WIDTH = 900


@pytest.fixture
def skin():
    rng = np.random.default_rng(1)
    pores = cv2.GaussianBlur(rng.normal(0, 1, (SIZE, SIZE)).astype(np.float32), (0, 0), 1)
    return np.clip(np.array([0.72, 0.52, 0.42], np.float32) * (1 + 0.05 * pores[..., None]), 0, 1)


@pytest.fixture
def mask():
    return np.ones((SIZE, SIZE), np.float32)


def dab(image, x, y, color, radius=5):
    blob = np.zeros(image.shape[:2], np.float32)
    cv2.circle(blob, (x, y), radius, 1, -1)
    blob = cv2.GaussianBlur(blob, (0, 0), 1.5)[..., None]
    return image * (1 - blob) + np.array(color, np.float32) * blob


class FakeFinder:
    """Stands in for the models: one face that fills the frame, or none."""

    def __init__(self):
        self.closed = False

    def faces(self, rgb8):
        if rgb8.mean() < 5:
            return []
        h, w = rgb8.shape[:2]
        points = np.full((478, 2), (w / 2, h / 2), np.float32)
        points[234], points[454], points[10], points[152] = (0, h / 2), (w, h / 2), (w / 2, 0), (w / 2, h)
        return [points]

    def mask(self, rgb8, points):
        h, w = rgb8.shape[:2]
        empty = np.zeros((h, w), np.float32)
        return np.ones((h, w), np.float32), [empty, empty], (0, h, 0, w)

    def close(self):
        self.closed = True


def run(monkeypatch, *arguments):
    monkeypatch.setattr(P, "SkinFinder", FakeFinder)
    monkeypatch.setattr(sys, "argv", ["pretouch.py", *map(str, arguments)])
    return P.main()


def write(path, image, bits=8):
    if bits == 16:
        tifffile.imwrite(path, P.to_int(image, 16), photometric="rgb")
    else:
        Image.fromarray(P.to_int(image, 8)).save(path)


def test_smoothing_evens_blotches_and_keeps_pores(skin, mask):
    rng = np.random.default_rng(2)
    blotches = cv2.GaussianBlur(rng.normal(0, 1, (SIZE, SIZE)).astype(np.float32), (0, 0), 9)
    blotchy = skin * (1 + 0.03 * blotches / blotches.std())[..., None]
    none = np.zeros_like(mask)
    result = P.smooth(blotchy, mask, [none, none], WIDTH)
    pores = lambda i: (i @ P.LUMA) - cv2.GaussianBlur(i @ P.LUMA, (0, 0), 2)
    patches = lambda i: cv2.GaussianBlur(i @ P.LUMA, (0, 0), 7).std()
    assert np.corrcoef(pores(blotchy).ravel(), pores(result).ravel())[0, 1] > 0.98
    assert patches(result) < 0.8 * patches(blotchy)


def test_healing_removes_red_spot_and_keeps_mole(skin, mask):
    marked = dab(dab(skin, 300, 300, (0.75, 0.25, 0.22)), 600, 600, (0.2, 0.13, 0.1))
    spots = P.find_spots(marked, mask, WIDTH)
    healed, _ = P.heal(marked, mask, WIDTH, spots)
    at = lambda i, x, y: i[y - 2:y + 3, x - 2:x + 3].mean((0, 1))
    normal = skin.mean((0, 1))
    assert np.abs(at(healed, 300, 300) - normal).max() < 0.06
    assert np.abs(at(healed, 600, 600) - at(marked, 600, 600)).max() < 0.01


def test_neutral_layer_changes_nothing(skin):
    assert np.allclose(P.soft_light(skin, np.full_like(skin, 0.5)), skin)
    assert P.neutral_int(np.array([0.5]), 8)[0] == 128


def test_skin_outside_the_mask_is_untouched(skin, mask):
    mask[:, SIZE // 2:] = 0
    none = np.zeros_like(mask)
    assert np.allclose(P.smooth(skin, mask, [none, none], WIDTH)[:, SIZE // 2:], skin[:, SIZE // 2:], atol=1e-6)


def test_16_bit_tiff_keeps_every_level(tmp_path, skin):
    write(tmp_path / "a.tif", skin, 16)
    rgb, bits, meta = P.load(tmp_path / "a.tif")
    P.save(tmp_path / "b.tif", rgb, bits, meta)
    assert bits == 16
    assert np.array_equal(tifffile.imread(tmp_path / "a.tif"), tifffile.imread(tmp_path / "b.tif"))


def test_batch_survives_bad_files_and_resumes(tmp_path, monkeypatch, capsys, skin):
    write(tmp_path / "good.png", skin)
    write(tmp_path / "empty.png", np.zeros_like(skin))
    write(tmp_path / "deep.tif", skin, 16)
    (tmp_path / "broken.jpg").write_bytes(b"not a photo")
    before = (tmp_path / "good.png").read_bytes()

    assert run(monkeypatch, tmp_path) == 1
    shown = capsys.readouterr().out
    assert "Finished 2 of 4" in shown and "broken.jpg" in shown and "no face found" in shown
    assert sorted(f.name for f in (tmp_path / "retouched").iterdir()) == ["deep_retouched.tif", "good_retouched.png"]
    assert tifffile.imread(tmp_path / "retouched" / "deep_retouched.tif").dtype == np.uint16
    assert (tmp_path / "good.png").read_bytes() == before

    (tmp_path / "broken.jpg").unlink()
    (tmp_path / "empty.png").unlink()
    assert run(monkeypatch, tmp_path) == 0
    assert "Skipping 2" in capsys.readouterr().out
    assert run(monkeypatch, tmp_path, "--overwrite") == 0
    assert "Finished 2 of 2" in capsys.readouterr().out


def test_same_names_do_not_overwrite_each_other(tmp_path):
    photos = [tmp_path / "a" / "IMG_1.NEF", tmp_path / "a" / "IMG_1.JPG", tmp_path / "b" / "IMG_1.JPG"]
    targets = [target for _, target in P.plan(photos, tmp_path / "out")]
    assert len({t.name.lower() for t in targets}) == 3
    assert len({t.stem.lower() for t in targets}) == 3


def test_photoshop_file_has_editable_layers(tmp_path, monkeypatch, skin):
    from psd_tools import PSDImage
    write(tmp_path / "a.png", skin)
    assert run(monkeypatch, tmp_path / "a.png", "--psd") == 0
    layers = [layer.name for layer in PSDImage.open(tmp_path / "retouched" / "a_layers.psd")]
    assert layers == ["Original", "Healing", "Skin smoothing", "Dodge and burn"]


def test_wrong_model_download_is_refused(tmp_path, monkeypatch):
    class Reply:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def read(self): return b"something else"
    monkeypatch.setattr(P, "MODELS", tmp_path / "models")
    monkeypatch.setattr(P.urllib.request, "urlopen", lambda *a, **k: Reply())
    with pytest.raises(SystemExit):
        P.model("face_landmarker.task")
    assert not (tmp_path / "models").exists()


def test_photoshop_runner_always_reports_back(tmp_path):
    runner = Path(P.__file__).with_name("photoshop_run.py")
    subprocess.run([sys.executable, runner, tmp_path, "5", "0.45"], check=True, timeout=120)
    assert (tmp_path / "done.txt").exists()
    assert "--strength must be between 0 and 1" in (tmp_path / "log.txt").read_text(encoding="utf-8")
