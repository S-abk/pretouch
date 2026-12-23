#!/usr/bin/env python3
"""Pretouch: smooth skin in beauty photos while keeping the real skin texture.

The photo is split by detail size, measured relative to the face:
  fine    pores, fine lines, peach fuzz   -> kept exactly as shot
  small   bumps, mottling, patchy color   -> smoothed
  medium  dark and bright patches         -> dodged and burned
  spots   blemishes and raised spots      -> healed with skin from beside them
  broad   face shape, light, makeup       -> kept
Nothing is blurred and no texture is invented.

  python pretouch.py photo.jpg                    one photo
  python pretouch.py shoot_folder -o retouched    a whole folder
  python pretouch.py photo.tif --strength 0.5 --compare
"""
import argparse
import hashlib
import os
import sys
import urllib.request
from pathlib import Path

import cv2
import numpy as np
import tifffile
from PIL import Image, ImageCms, ImageOps

MODELS = Path(__file__).resolve().parent / "models"
MODEL_SITE = "https://storage.googleapis.com/mediapipe-models/"
MODEL_FILES = {  # name: (address, SHA-256)
    "face_landmarker.task": (
        "face_landmarker/face_landmarker/float16/1/face_landmarker.task", "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"),
    "selfie_multiclass_256x256.tflite": (
        "image_segmenter/selfie_multiclass_256x256/float32/1/selfie_multiclass_256x256.tflite", "c6748b1253a99067ef71f7e26ca71096cd449baefa8f101900ea23016507e0e0"),
}
RAW = {".nef", ".cr2", ".cr3", ".arw", ".raf", ".dng", ".orf", ".rw2"}
EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"} | RAW
LUMA = np.array([0.299, 0.587, 0.114], np.float32)

# Detail sizes as a fraction of face width. Below FINE is texture and is kept,
# FINE to PATCH is smoothed, PATCH to BROAD is dodged and burned.
FINE, PATCH, BROAD = 0.006, 0.022, 0.07
DARK = 0.03  # keeps noise in near-black areas from counting as detail

# Rings of face-mesh landmarks around areas that must stay untouched.
RIGHT_EYE = [33, 246, 161, 160, 159, 158, 157, 173, 133, 155, 154, 153, 145, 144, 163, 7]
LEFT_EYE = [263, 466, 388, 387, 386, 385, 384, 398, 362, 382, 381, 380, 374, 373, 390, 249]
RIGHT_BROW = [70, 63, 105, 66, 107, 55, 65, 52, 53, 46]
LEFT_BROW = [300, 293, 334, 296, 336, 285, 295, 282, 283, 276]
RIGHT_UNDER_EYE = [33, 7, 163, 144, 145, 153, 154, 155, 133, 31, 228, 229, 230, 231, 232, 233, 118, 119, 120]
LEFT_UNDER_EYE = [263, 249, 390, 373, 374, 380, 381, 382, 362, 261, 448, 449, 450, 451, 452, 453, 347, 348, 349]
NOSE = [168, 193, 417, 122, 351, 196, 419, 198, 420, 49, 279, 64, 294, 98, 327, 2]
LIPS = [61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291, 375, 321, 405, 314, 17, 84, 181, 91, 146]
RIGHT_NOSTRIL = [98, 97, 99, 60, 75]
LEFT_NOSTRIL = [327, 326, 328, 290, 305]
# (ring, how far to grow it, as a fraction of face width)
PROTECTED = [(RIGHT_EYE, 0.022), (LEFT_EYE, 0.022), (LIPS, 0.012), (RIGHT_NOSTRIL, 0.008), (LEFT_NOSTRIL, 0.008)]


def load(path):
    """Return RGB float32 in 0..1, bit depth, and metadata to write back."""
    if path.suffix.lower() in RAW:
        import rawpy
        with rawpy.imread(str(path)) as raw:
            pixels = raw.postprocess(use_camera_wb=True, output_bps=16)
        return pixels.astype(np.float32) / 65535, 16, {"icc": ImageCms.ImageCmsProfile(
            ImageCms.createProfile("sRGB")).tobytes()}
    if path.suffix.lower() in {".tif", ".tiff"}:
        with tifffile.TiffFile(path) as tif:
            page = tif.pages[0]
            pixels = page.asarray()
            icc = page.tags.get("InterColorProfile")
            photometric = page.photometric.name
        if pixels.dtype == np.uint16:
            if photometric != "RGB" or pixels.ndim != 3 or pixels.shape[2] < 3:
                raise ValueError("16-bit TIFFs must be RGB")
            return pixels[..., :3].astype(np.float32) / 65535, 16, {"icc": icc and icc.value}
    if path.suffix.lower() == ".png":
        raw = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if raw is not None and raw.dtype == np.uint16 and raw.ndim == 3:
            with Image.open(path) as im:
                icc = im.info.get("icc_profile")
            return raw[..., 2::-1].astype(np.float32) / 65535, 16, {"icc": icc}
    with Image.open(path) as im:
        if im.mode == "CMYK":
            raise ValueError("CMYK is not supported, convert to RGB first")
        im = ImageOps.exif_transpose(im)
        meta = {"icc": im.info.get("icc_profile"), "exif": im.getexif().tobytes()}
        return np.asarray(im.convert("RGB"), np.float32) / 255, 8, meta


def save(path, rgb, bits, meta):
    icc = meta.get("icc")
    if bits == 16:
        tifffile.imwrite(path, to_int(rgb, 16), photometric="rgb", iccprofile=icc)
        return
    options = {"icc_profile": icc} if icc else {}
    if meta.get("exif"):
        options["exif"] = meta["exif"]
    if path.suffix.lower() in {".jpg", ".jpeg"}:
        options.update(quality=97, subsampling=0)
    Image.fromarray(to_int(rgb, 8)).save(path, **options)


def to_int(rgb, bits):
    top = 2 ** bits - 1
    return np.rint(np.clip(rgb, 0, 1) * top).astype(np.uint16 if bits == 16 else np.uint8)


def model(name):
    """Return a model's bytes, downloading it from Google the first time."""
    address, expected = MODEL_FILES[name]
    path = MODELS / name
    if path.exists():
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == expected:
            return data
    print(f"Downloading {name} (first run only)...", flush=True)
    try:
        with urllib.request.urlopen(MODEL_SITE + address, timeout=60) as reply:
            data = reply.read()
    except OSError as error:
        raise SystemExit(f"Could not download {name}: {error}. Check your connection and try again.")
    if hashlib.sha256(data).hexdigest() != expected:
        raise SystemExit(f"The downloaded {name} is not the expected file, so it was not used.")
    MODELS.mkdir(exist_ok=True)
    path.write_bytes(data)
    return data


class SkinFinder:
    """Finds faces, and a soft skin mask that leaves out features and hair."""

    def __init__(self):
        import mediapipe as mp
        from mediapipe.tasks import python as tasks
        from mediapipe.tasks.python import vision

        self.mp = mp
        base = lambda name: tasks.BaseOptions(model_asset_buffer=model(name))
        self.landmarker = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=base("face_landmarker.task"), num_faces=10))
        self.segmenter = vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(
            base_options=base("selfie_multiclass_256x256.tflite"), output_confidence_masks=True))

    def close(self):
        self.landmarker.close()
        self.segmenter.close()

    def _image(self, rgb8):
        return self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb8))

    def faces(self, rgb8):
        h, w = rgb8.shape[:2]
        scale = min(1, 1600 / max(h, w))
        small = cv2.resize(rgb8, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        found = self.landmarker.detect(self._image(small)).face_landmarks
        if not found:
            # Tightly cropped faces are easier to find with some space around them.
            pad = max(small.shape[:2]) // 3
            wide = cv2.copyMakeBorder(small, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(128, 128, 128))
            found = self.landmarker.detect(self._image(wide)).face_landmarks
            wh, ww = wide.shape[:2]
            return [np.array([((p.x * ww - pad) / scale, (p.y * wh - pad) / scale) for p in face], np.float32)
                    for face in found]
        return [np.array([(p.x * w, p.y * h) for p in face], np.float32) for face in found]

    def mask(self, rgb8, points):
        """Return (skin mask 0..1, [under-eye, nose] areas 0..1, crop box) for one face, its neck and nearby skin."""
        h, w = rgb8.shape[:2]
        width = face_width(points)
        cx, cy = (points.min(0) + points.max(0)) / 2
        # The segmenter sees 256 px, so give it a crop around the head.
        half = 1.25 * width
        x0, x1 = int(max(0, cx - half)), int(min(w, cx + half))
        y0, y1 = int(max(0, cy - half)), int(min(h, cy + half))
        crop = rgb8[y0:y1, x0:x1]
        small_scale = min(1, 1024 / max(crop.shape[:2]))
        small = cv2.resize(crop, None, fx=small_scale, fy=small_scale, interpolation=cv2.INTER_AREA)
        layers = self.segmenter.segment(self._image(small)).confidence_masks
        body, face = (np.squeeze(layers[i].numpy_view()).astype(np.float32) for i in (2, 3))
        # Hands wear gloves, nail polish and rings, so body skin must also match in color.
        skin = body + face
        strict = body / (skin + 1e-3)
        guide = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
        skin = guided_filter(guide, skin.astype(np.float32), max(2, int(width * small_scale * 0.02)), 1e-3)
        skin = np.clip((skin - 0.5) / 0.4, 0, 1)

        local = (points - (x0, y0)) * small_scale
        fw = width * small_scale
        keep = np.zeros(skin.shape, np.uint8)
        for ring, grow in PROTECTED:
            hull = cv2.convexHull(np.rint(local[ring]).astype(np.int32))
            cv2.fillConvexPoly(keep, hull, 255)
            cv2.polylines(keep, [hull], True, 255, max(1, int(2 * grow * fw)))
        keep = np.maximum(keep, brow_hair(guide, local, fw))
        feather = cv2.GaussianBlur(keep.astype(np.float32) / 255, (0, 0), max(0.8, 0.007 * fw))
        skin *= 1 - np.clip(feather * 1.6, 0, 1)

        strict = np.maximum(strict, 1 - self._area(local, (list(range(len(local))),), skin.shape, fw))
        skin *= skin_colored(small, skin, face, strict, fw)
        areas = [self._area(local, rings, skin.shape, fw) for rings in
                 ((RIGHT_UNDER_EYE, LEFT_UNDER_EYE), (NOSE,))]

        # Fade out toward the crop border so there is never a visible seam.
        yy, xx = np.mgrid[0:skin.shape[0], 0:skin.shape[1]].astype(np.float32)
        yy, xx = yy / small_scale + y0, xx / small_scale + x0
        distance = np.maximum(abs(xx - cx), abs(yy - cy)) / half
        skin *= np.clip((1 - distance) / 0.15, 0, 1)
        skin, *areas = (cv2.resize(a, (x1 - x0, y1 - y0), interpolation=cv2.INTER_LINEAR) for a in (skin, *areas))
        return skin, areas, (y0, y1, x0, x1)

    @staticmethod
    def _area(points, rings, shape, width):
        area = np.zeros(shape, np.uint8)
        for ring in rings:
            cv2.fillConvexPoly(area, cv2.convexHull(np.rint(points[ring]).astype(np.int32)), 255)
        return cv2.GaussianBlur(area.astype(np.float32) / 255, (0, 0), 0.015 * width)


def face_width(points):
    """Cheek-to-cheek or brow-to-chin based size, so turned heads also work."""
    across = np.linalg.norm(points[234] - points[454])
    down = np.linalg.norm(points[10] - points[152])
    return float(max(across, 0.75 * down))


def brow_hair(luma, points, width):
    """0..255 where there is brow hair, so bare skin around it is still treated."""
    zone = np.zeros(luma.shape, np.uint8)
    for ring in (RIGHT_BROW, LEFT_BROW):
        hull = cv2.convexHull(np.rint(points[ring]).astype(np.int32))
        cv2.fillConvexPoly(zone, hull, 255)
        cv2.polylines(zone, [hull], True, 255, max(1, int(0.05 * width)))
    odd = lambda fraction: 2 * max(1, int(fraction * width / 2)) + 1
    level = cv2.GaussianBlur(luma, (0, 0), max(0.8, 0.004 * width))
    around = cv2.GaussianBlur(cv2.dilate(level, np.ones((odd(0.06),) * 2)), (0, 0), 0.02 * width)
    hair = np.clip((1 - level / (around + 1e-3) - 0.15) / 0.12, 0, 1)
    hair = cv2.dilate(hair, np.ones((odd(0.012),) * 2))
    zone = cv2.GaussianBlur(zone.astype(np.float32), (0, 0), 0.01 * width)
    return (hair * zone).astype(np.uint8)


def skin_colored(rgb8, mask, face, strict, width):
    """1 where the color fits this person's skin, 0 for nails, jewelry and fruit."""
    rgb = cv2.GaussianBlur(rgb8, (0, 0), max(0.8, 0.008 * width)).astype(np.float32) / 255
    hue = rgb / (rgb.sum(2, keepdims=True) + 0.05)
    solid = (mask > 0.9) & (face > 0.8)
    if not solid.any():
        return np.ones(mask.shape, np.float32)
    center = np.median(hue[solid], axis=0)
    distance = np.linalg.norm(hue - center, axis=2)
    # Color is unreliable in deep shadow, so trust it less there.
    trust = np.clip(rgb.mean(2) / 0.18, 0, 1)
    distance *= trust + (1 - trust) * strict
    limit = float(np.clip(4 * np.median(distance[solid]), 0.07, 0.11))
    limit = limit * (1.5 - 0.5 * strict)
    fits = np.clip((1.5 * limit - distance) / (0.5 * limit), 0, 1)
    # Dark gray things in warm light, such as gloves, are too pale to be skin.
    richness = 1 - rgb.min(2) / (rgb.max(2) + 0.02)
    usual = float(np.median(richness[solid]))
    dark = 1 - ramp(rgb.mean(2) / float(np.median(rgb.mean(2)[solid])), 0.5, 0.8)
    return fits * (1 - strict * dark * (1 - ramp(richness / (usual + 1e-3), 0.65, 0.85)))


def guided_filter(guide, src, radius, eps):
    box = lambda a: cv2.blur(a, (2 * radius + 1, 2 * radius + 1))
    mg, ms = box(guide), box(src)
    a = (box(guide * src) - mg * ms) / (box(guide * guide) - mg * mg + eps)
    return box(a) * guide + box(ms - a * mg)


def skin_blur(values, mask, sigma):
    """Gaussian blur that only averages skin, so hair and lips never bleed in."""
    h, w = mask.shape
    step = max(1, int(sigma / 3))
    if step > 1:
        size = (max(1, w // step), max(1, h // step))
        shrink = lambda a: cv2.resize(a, size, interpolation=cv2.INTER_AREA)
    else:
        shrink = lambda a: a
    weight = mask + 1e-4
    top = cv2.GaussianBlur(shrink(values * (weight[..., None] if values.ndim == 3 else weight)),
                           (0, 0), sigma / step)
    bottom = cv2.GaussianBlur(shrink(weight), (0, 0), sigma / step)
    out = top / (bottom[..., None] if values.ndim == 3 else bottom)
    return cv2.resize(out, (w, h), interpolation=cv2.INTER_CUBIC) if step > 1 else out


def soften_strong(values, mask, floor, cap):
    """Keep ordinary unevenness, drop strong contrast, which is structure
    (nose edge, smile lines, cast shadows, moles) and must not be flattened."""
    solid = mask > 0.9
    typical = 1.4826 * np.median(np.abs(values[solid][::7])) if solid.any() else floor
    limit = np.clip(3 * typical, floor, cap)
    return values / (1 + (values / limit) ** 4)


def ramp(values, low, high):
    return np.clip((values - low) / (high - low), 0, 1)


def log_luma(luma):
    return np.log(luma + DARK)


def find_spots(rgb, mask, width, only_inflamed=False, keep_faint=False, least=3.5):
    """Find small round marks. Returns (x, y, radius, keep) in pixels.

    Raised, light, reddish and faintly dark marks are blemishes to heal.
    Clearly dark ones are moles, which belong to the person, so keep is True.
    """
    scale = min(1, 1200 / width)
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    skin = cv2.resize(mask, small.shape[1::-1], interpolation=cv2.INTER_AREA)
    w = width * scale
    luma = small @ LUMA
    light = log_luma(luma)
    red = small[..., 0] / (small.sum(2) + 3 * DARK) * 3
    inside = cv2.erode(skin, np.ones((2 * int(0.012 * w) + 1,) * 2)) > 0.9
    found = []
    for size in (0.0032, 0.005, 0.0075):
        sigma = size * w
        if sigma < 1.4:  # too few pixels to tell a spot from noise
            continue
        for values, floor, sign in ((light, 0.018, 1), (light, 0.022, -1), (red, 0.012, 1)):
            blob = sign * (skin_blur(values, skin, sigma) - skin_blur(values, skin, 1.8 * sigma))
            # Compare with the usual texture nearby, so shine and pores do not count.
            usual = np.sqrt(np.maximum(skin_blur(blob ** 2, skin, 0.045 * w), 0))
            score = blob / (usual + 1e-4)
            peak = blob == cv2.dilate(blob, np.ones((2 * int(1.5 * sigma) + 1,) * 2))
            ys, xs = np.nonzero(peak & inside & (score > least) & (blob > floor))
            if not len(ys):
                continue
            xx, yy = cv2.Sobel(blob, -1, 2, 0, ksize=5), cv2.Sobel(blob, -1, 0, 2, ksize=5)
            xy = cv2.Sobel(blob, -1, 1, 1, ksize=5)
            for y, x in zip(ys, xs):
                half, spread = (xx[y, x] + yy[y, x]) / 2, np.hypot((xx[y, x] - yy[y, x]) / 2, xy[y, x])
                # Both curvatures must be alike, otherwise it is a line or a hair.
                if half + spread < 0 and (half + spread) / (half - spread) > 0.35:
                    found.append((score[y, x], x, y, 2.4 * sigma))
    around = skin_blur(light, skin, 0.02 * w)
    red_around = skin_blur(red, skin, 0.02 * w)
    chosen, faint = [], []
    for score, x, y, radius in sorted(found, reverse=True):
        if all((x - a) ** 2 + (y - b) ** 2 > (0.8 * (radius + c)) ** 2 for a, b, c, _ in chosen):
            n = max(1, int(radius / 2.4))
            core = np.s_[max(0, y - n):y + n + 1, max(0, x - n):x + n + 1]
            dark = light[core].mean() - around[y, x] < -0.11
            inflamed = red[core].mean() - red_around[y, x] > 0.07
            if inflamed or not only_inflamed:
                chosen.append((x, y, radius, bool(dark and not inflamed)))
                faint.append(bool(light[core].mean() < around[y, x]))  # freckles are darker, bumps lighter
    return [(x / scale, y / scale, c / scale, keep or (keep_faint and mark))
            for (x, y, c, keep), mark in list(zip(chosen, faint))[:250]]


def heal(rgb, mask, width, spots, match_texture=False):
    """Replace each spot with real skin texture from right beside it."""
    h, w = mask.shape
    marks = np.zeros((h, w), np.uint8)
    for x, y, radius, _ in spots:
        cv2.circle(marks, (int(x), int(y)), int(1.3 * radius), 255, -1)
    clean = mask * (marks == 0)
    tone = skin_blur(rgb, clean, 0.007 * width)
    if match_texture:
        # Shine is rough in one place and smooth in the next, so compare that too.
        light = log_luma(rgb @ LUMA)
        rough = skin_blur((light - skin_blur(light, clean, 0.003 * width)) ** 2, clean, 0.006 * width)
        rough = np.log(np.sqrt(np.maximum(rough, 0)) + 0.005)
    out, where = rgb.copy(), np.zeros((h, w), np.float32)
    for x, y, radius, keep in spots:
        if keep:
            continue
        x, y, n = int(x), int(y), int(1.6 * radius)
        if x < n or y < n or x + n >= w or y + n >= h:
            continue
        here = np.s_[y - n:y + n + 1, x - n:x + n + 1]
        best, donor = 1e9, None
        for reach in (2.8, 3.8, 5):
            for angle in np.arange(0, 2 * np.pi, np.pi / 6):
                a, b = int(x + reach * radius * np.cos(angle)), int(y + reach * radius * np.sin(angle))
                if a < n or b < n or a + n >= w or b + n >= h:
                    continue
                there = np.s_[b - n:b + n + 1, a - n:a + n + 1]
                cost = 4 * (1 - clean[there].mean()) + np.abs(tone[there] - tone[here]).mean() / (tone[here].mean() + DARK)
                if match_texture:
                    cost += 0.8 * abs(float(rough[there].mean() - rough[here].mean()))
                if cost < best:
                    best, donor = cost, there
        if donor is None or best > (0.2 if match_texture else 0.5):
            continue
        yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
        blend = ramp(-np.hypot(xx, yy), -1.5 * radius, -0.9 * radius).astype(np.float32) * mask[here]
        patch = np.clip(rgb[donor] * (tone[here] + DARK) / (tone[donor] + DARK), 0, 1)
        if match_texture:  # matching the tone must not create new sparkles
            patch = np.minimum(patch, np.percentile(rgb[here], 97, axis=(0, 1)))
        out[here] += blend[..., None] * (patch - out[here])
        where[here] = np.maximum(where[here], blend)
    return out, where


def smooth(rgb, mask, areas, width, strength=0.7, texture=1.0):
    """Even out bumps and mottling just larger than pores, and patchy color.

    Light changes are applied as exposure, so color keeps its richness.
    """
    under_eye, nose = areas
    luma = rgb @ LUMA
    light = log_luma(luma)
    base = skin_blur(light, mask, FINE * width)
    bumps = soften_strong(base - skin_blur(light, mask, PATCH * width), mask, 0.02, 0.09)
    shine = highlights(base, mask)
    change = -strength * (1 - 0.6 * shine) * (1 - 0.4 * nose) * bumps + (texture - 1) * (light - base)
    # Fine lines under the eye are eased, not removed.
    lines = skin_blur(light, mask, 0.0018 * width) - base
    change -= 0.45 * strength * under_eye * lines
    exposure = np.exp(mask * change * luma / (luma + DARK))

    (small, skin), w = shrink(width, rgb, mask)
    tint = small / (small @ LUMA + DARK)[..., None]
    patchy = skin_blur(tint, skin, 0.004 * w) - skin_blur(tint, skin, 0.03 * w)
    patchy = patchy / (1 + (np.abs(patchy).max(2, keepdims=True) / 0.12) ** 4)
    patchy = cv2.resize(patchy, mask.shape[1::-1], interpolation=cv2.INTER_LINEAR)
    # Half way at most: some warmth and color change is what makes skin look alive.
    amount = 0.6 * strength * mask * (1 - 0.6 * shine) * (1 - 0.6 * nose)
    return (rgb - (amount * luma)[..., None] * patchy) * exposure[..., None]


def highlights(light, mask):
    """0..1, rising through the brightest part of this face's skin."""
    solid = mask > 0.9
    if not solid.any():
        return np.zeros_like(light)
    low, high = np.percentile(light[solid][::7], (75, 96))
    return ramp(light, low, max(high, low + 0.05))


def shrink(width, *images):
    """Shrink images that will only be used through blurs of FINE size or more."""
    step = max(1, int(FINE * width / 4))
    size = (max(1, images[0].shape[1] // step), max(1, images[0].shape[0] // step))
    return [cv2.resize(a, size, interpolation=cv2.INTER_AREA) for a in images], width / step


def dodge_burn_layer(rgb, mask, areas, width, amount):
    """Paint a Soft Light layer: 0.5 is neutral, lighter dodges, darker burns.

    It targets patches between bump size and the broad light on the face.
    Dark patches are lifted, bright ones held back by half and highlights are
    left alone. The layer carries a trace of color, because plain gray would
    wash out the skin it lifts.
    """
    full = mask.shape[1::-1]
    (rgb, mask, under_eye, nose), width = shrink(width, rgb, mask, *areas)
    luma = rgb @ LUMA
    light = log_luma(luma)
    local = skin_blur(light, mask, PATCH * width)
    broad = skin_blur(light, mask, BROAD * width)
    patches = local - broad
    even = soften_strong(patches, mask, 0.03, 0.10)
    # Shadows under the eye are deeper than other patches, and wanted gone.
    eye = patches / (1 + (patches / 0.45) ** 4)
    even += under_eye * (np.minimum(eye, 0) - np.minimum(even, 0))
    # Leave hard light and shadow edges alone.
    edge = np.abs(skin_blur(light, mask, FINE * width) - local)
    edge = skin_blur(ramp(edge, 0.10, 0.22), mask, PATCH * width)
    calm = 1 - ramp(edge, 0.05, 0.3) * (1 - 0.7 * under_eye)
    # The light and shadow on the nose are its shape, so barely touch them.
    calm *= 1 - 0.8 * nose
    change = -amount * calm * np.where(even < 0, even, 0.5 * (1 - highlights(local, mask)) * even)
    gain = np.exp(mask * change)[..., None]
    # Solve the Soft Light formula for the layer value that gives this gain.
    level = np.clip(skin_blur(rgb, mask, FINE * width), 0.01, 0.98)
    room = np.where(gain > 1, np.sqrt(level) - level, level - level ** 2)
    layer = np.clip(0.5 + 0.5 * level * (gain - 1) / np.maximum(room, 0.01), 0.15, 0.85)
    return cv2.resize(layer, full, interpolation=cv2.INTER_LINEAR)


def soft_light(rgb, layer):
    """Photoshop's Soft Light blend."""
    lift = 2 * layer - 1
    return np.where(lift > 0, rgb + lift * (np.sqrt(rgb) - rgb), rgb + lift * (rgb - rgb * rgb))


def retouch(rgb, finder, strength=0.7, texture=1.0, dodge_burn=0.45, healing=True, heal_moles=False, keep_freckles=False, heal_shine=True):
    """Return the retouched image and the layers that produced it."""
    rgb8 = to_int(rgb, 8)
    healed, smoothed = rgb.copy(), rgb.copy()
    painted = np.full(rgb.shape, 0.5, np.float32)
    total, spots_mask, spots = np.zeros(rgb.shape[:2], np.float32), np.zeros(rgb.shape[:2], np.float32), []
    if keep_freckles:
        strength *= 0.5  # smoothing also fades the freckles too small to find
    faces = finder.faces(rgb8)
    for points in faces:
        mask, areas, (y0, y1, x0, x1) = finder.mask(rgb8, points)
        box, width = np.s_[y0:y1, x0:x1], face_width(points)
        # Where two faces' crops overlap, skin is only treated once.
        mask = np.clip(mask - total[box], 0, 1)
        skin, mask = mask, mask * (1 - busy(rgb[box], mask, width))
        if healing:
            marks = find_spots(rgb[box], mask, width, keep_faint=keep_freckles)
            # A sore spot can be as contrasty as hair, so look for those separately.
            sore = [m for m in find_spots(rgb[box], skin, width, only_inflamed=True)
                    if mask[int(m[1]), int(m[0])] < 0.9
                    and mask[max(0, int(m[1] - 5 * m[2])):int(m[1] + 5 * m[2]),
                             max(0, int(m[0] - 5 * m[2])):int(m[0] + 5 * m[2])].mean() > 0.75
                    or any(keep and np.hypot(m[0] - x, m[1] - y) < 0.5 * radius for x, y, radius, keep in marks)]
            for x, y, radius, _ in sore:
                here = np.zeros_like(mask)
                cv2.circle(here, (int(x), int(y)), int(6 * radius), 1, -1)
                mask = np.where(here > 0, skin, mask)
            marks = sore + [m for m in marks if all(np.hypot(m[0] - x, m[1] - y) > radius for x, y, radius, _ in sore)]
            if heal_moles:
                marks = [(x, y, radius, False) for x, y, radius, _ in marks]
            if heal_shine and not keep_freckles:  # freckles in shine look like bumps
                extra, extra_mask = shine_spots(rgb[box], skin, mask, width, marks)
                if heal_moles:
                    extra = [(x, y, radius, False) for x, y, radius, _ in extra]
                healed[box], shone = heal(healed[box], extra_mask, width, extra, match_texture=True)
                spots_mask[box] = np.maximum(spots_mask[box], shone)
                spots += [(x + x0, y + y0, radius, keep) for x, y, radius, keep in extra]
            healed[box], where = heal(healed[box], mask, width, marks)
            spots_mask[box] = np.maximum(spots_mask[box], where)
            spots += [(x + x0, y + y0, radius, keep) for x, y, radius, keep in marks]
        even = mask
        if keep_freckles and healing:
            # Smoothing would fade freckles, so leave a soft hole around each one.
            holes = np.zeros(mask.shape, np.uint8)
            for x, y, radius, keep in marks:
                if keep:
                    cv2.circle(holes, (int(x), int(y)), int(1.2 * radius), 255, -1)
            even = mask * (1 - cv2.GaussianBlur(holes.astype(np.float32) / 255, (0, 0), 0.003 * width))
        smoothed[box] = np.clip(smooth(healed[box], even, areas, width, strength, texture), 0, 1)
        painted[box] += dodge_burn_layer(smoothed[box], mask, areas, width, dodge_burn) - 0.5
        total[box] += mask
    layers = {"healed": healed, "healed_mask": spots_mask, "smoothed": smoothed,
              "dodge_burn": painted, "mask": total, "spots": spots}
    return soft_light(smoothed, painted), layers, len(faces)


def shine_spots(rgb, skin, mask, width, known):
    """Find bumps in bright shine, which the main pass skips as too contrasty.

    Returns the spots and the mask to heal them with. Only healing uses it, so
    the shine itself is not smoothed.
    """
    (small, inner), w = shrink(width, rgb, skin)
    small = skin_blur(small, inner, 0.02 * w)
    shine = highlights(log_luma(small @ LUMA), inner)
    shine = cv2.resize(shine * (inner > 0.9), mask.shape[1::-1], interpolation=cv2.INTER_LINEAR)
    light = log_luma(rgb @ LUMA)
    found, healing_mask = [], mask.copy()
    for x, y, radius, keep in find_spots(rgb, skin, width, least=2.8):
        n = int(5 * radius)
        near = np.s_[max(0, int(y) - n):int(y) + n, max(0, int(x) - n):int(x) + n]
        core = max(1, int(radius / 3))
        middle = light[int(y) - core:int(y) + core + 1, int(x) - core:int(x) + core + 1].mean()
        # Bright glints are the shine itself. Only bumps that interrupt it count.
        if (middle > light[near].mean() - 0.04 or radius > 0.013 * width
                or shine[int(y), int(x)] < 0.3 or skin[near].mean() < 0.95
                or any(np.hypot(x - a, y - b) < radius + c for a, b, c, _ in known)):
            continue
        found.append((x, y, radius, keep))
        here = np.zeros_like(mask[near], np.uint8)
        cv2.circle(here, (int(x) - near[1].start, int(y) - near[0].start), int(5 * radius), 1, -1)
        healing_mask[near] = np.where(here > 0, skin[near], healing_mask[near])
    return found, healing_mask


def busy(rgb, mask, width):
    """1 where detail is far stronger than this person's skin: beard, lashes,
    stray hair, jewelry and tools."""
    luma = rgb @ LUMA
    light = log_luma(luma)
    detail = light - skin_blur(light, mask, 0.004 * width)
    energy = np.sqrt(np.maximum(skin_blur(detail ** 2, mask, 0.008 * width), 0))
    solid = mask > 0.9
    if not solid.any():
        return np.zeros_like(luma)
    usual = max(float(np.median(energy[solid][::7])), 0.012)
    # Gray and white beards are pale as well, so less detail is enough to tell.
    (small, skin), w = shrink(width, rgb, mask)
    small = skin_blur(small, skin, 0.01 * w)
    richness = 1 - small.min(2) / (small.max(2) + 0.02)
    pale = 1 - ramp(richness / (float(np.median(richness[skin > 0.9])) + 1e-3), 0.35, 0.6)
    pale = cv2.resize(pale, mask.shape[1::-1], interpolation=cv2.INTER_LINEAR)
    return np.maximum(ramp(energy / usual, 2.2, 3.4), pale * ramp(energy / usual, 1.4, 2.0))


def save_psd(path, original, layers, meta):
    """Original, skin smoothing and dodge and burn as separate layers."""
    from psd_tools import PSDImage
    from psd_tools.constants import BlendMode, Resource
    from psd_tools.psd.image_resources import ImageResource

    # Each layer already fades out by itself, so only cut away untouched areas.
    def cut(image, mask):
        alpha = np.where(mask > 0, 255, 0).astype(np.uint8)
        return Image.fromarray(np.dstack([to_int(image, 8), alpha]), "RGBA")

    base = Image.fromarray(to_int(original, 8))
    psd = PSDImage.new("RGB", base.size)
    psd.create_pixel_layer(base, name="Original")
    psd.create_pixel_layer(cut(layers["healed"], layers["healed_mask"]), name="Healing")
    psd.create_pixel_layer(cut(layers["smoothed"], layers["mask"]), name="Skin smoothing")
    psd.create_pixel_layer(Image.fromarray(neutral_int(layers["dodge_burn"], 8)), name="Dodge and burn",
                           blend_mode=BlendMode.SOFT_LIGHT)
    if meta.get("icc"):
        psd.image_resources[Resource.ICC_PROFILE] = ImageResource(
            key=Resource.ICC_PROFILE, data=meta["icc"])
    psd.save(path)


def neutral_int(layer, bits):
    """Like to_int, but 0.5 lands on Photoshop's neutral gray (128 of 255)."""
    top = 2 ** bits
    return np.clip(np.rint(layer * top), 0, top - 1).astype(np.uint16 if bits == 16 else np.uint8)


def save_layers(folder, layers, meta):
    """Full-frame 16-bit TIFFs that the Photoshop script stacks in the document."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, pixels in (("1_healing", to_int(layers["healed"], 16)),
                         ("2_smoothing", to_int(layers["smoothed"], 16)),
                         ("3_dodge_burn", neutral_int(layers["dodge_burn"], 16))):
        tifffile.imwrite(folder / f"{name}.tif", pixels, photometric="rgb", iccprofile=meta.get("icc"))


def save_compare(path, before, after, meta):
    scale = min(1, 2000 / before.shape[0])
    pair = [cv2.resize(to_int(image, 8), None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            for image in (before, after)]
    gap = np.full((pair[0].shape[0], 12, 3), 255, np.uint8)
    options = {"icc_profile": meta["icc"]} if meta.get("icc") else {}
    Image.fromarray(np.hstack([pair[0], gap, pair[1]])).save(path, quality=94, **options)


def find_photos(items):
    photos = []
    for item in items:
        if item.is_dir():
            photos += sorted(f for f in item.iterdir()
                             if f.suffix.lower() in EXTENSIONS and not f.name.startswith("."))
        else:
            photos.append(item)
    return photos


def is_16_bit(photo):
    kind = photo.suffix.lower()
    try:
        if kind in {".tif", ".tiff"}:
            with tifffile.TiffFile(photo) as tif:
                return tif.pages[0].dtype == np.uint16
        if kind == ".png":
            with open(photo, "rb") as file:
                return file.read(25)[24:] == b"\x10"
    except Exception:  # unreadable files are reported when their turn comes
        return False
    return kind in RAW


def plan(photos, output):
    """Pair each photo with its result file, keeping names apart when a folder
    holds both IMG_1.NEF and IMG_1.JPG."""
    def key(photo):
        return (output or photo.parent / "retouched", photo.stem.lower())

    counts = {}
    for photo in photos:
        counts[key(photo)] = counts.get(key(photo), 0) + 1
    jobs, used = [], set()
    for photo in photos:
        name = photo.stem
        if counts[key(photo)] > 1:
            name += "_" + photo.suffix[1:].lower()
        folder, unique, number = key(photo)[0], name, 2
        while (folder, unique.lower()) in used:  # same name from two shoot folders
            unique, number = f"{name}_{number}", number + 1
        used.add((folder, unique.lower()))
        suffix = ".tif" if is_16_bit(photo) else photo.suffix
        jobs.append((photo, folder / f"{unique}_retouched{suffix}"))
    return jobs


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("input", type=Path, nargs="+", help="photos or folders (JPEG, PNG, TIFF or camera raw)")
    p.add_argument("-o", "--output", type=Path, help="output folder (default: 'retouched' beside each photo)")
    p.add_argument("--strength", type=float, default=0.7, help="skin smoothing, 0 to 1 (default 0.7)")
    p.add_argument("--dodge-burn", type=float, default=0.45, help="evening of dark and bright patches, 0 to 1 (default 0.45)")
    p.add_argument("--texture", type=float, default=1.0, help="pore contrast, 1 = exactly as shot")
    p.add_argument("--no-heal", action="store_true", help="leave blemishes as they are")
    p.add_argument("--keep-freckles", action="store_true", help="for freckled skin: heal only raised bumps, smooth half as much")
    p.add_argument("--no-heal-shine", action="store_true", help="leave bumps inside bright shine as they are")
    p.add_argument("--heal-moles", action="store_true", help="also remove moles and dark marks")
    p.add_argument("--overwrite", action="store_true", help="redo photos that are already finished")
    p.add_argument("--psd", action="store_true", help="also write a layered 8-bit Photoshop file")
    p.add_argument("--compare", action="store_true", help="also write a side-by-side before and after JPEG")
    p.add_argument("--layers", type=Path, help="write 16-bit layer files here (used by the Photoshop script)")
    p.add_argument("--mask", action="store_true", help="also write the skin mask")
    a = p.parse_args()
    if not 0 <= a.strength <= 1:
        p.error("--strength must be between 0 and 1")
    if not 0 <= a.dodge_burn <= 1:
        p.error("--dodge-burn must be between 0 and 1")
    photos = find_photos(a.input)
    if not photos:
        p.error("no photos found")
    jobs = plan(photos, a.output)
    todo = [job for job in jobs if a.overwrite or not job[1].exists()]
    skipped = len(jobs) - len(todo)
    if skipped:
        print(f"Skipping {skipped} already finished (use --overwrite to redo them)")
    if not todo:
        return 0

    finder, problems = SkinFinder(), []
    for number, (photo, target) in enumerate(todo, 1):
        label = f"[{number}/{len(todo)}] {photo.name}"
        name = target.stem.removesuffix("_retouched")
        try:
            rgb, bits, meta = load(photo)
            result, layers, faces = retouch(rgb, finder, a.strength, a.texture, a.dodge_burn,
                                            not a.no_heal, a.heal_moles, a.keep_freckles, not a.no_heal_shine)
            if not faces:
                problems.append(f"{photo.name}: no face found")
                print(f"{label}: no face found, skipped", flush=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if a.compare:
                save_compare(target.with_name(f"{name}_before_after.jpg"), rgb, result, meta)
            if a.layers:
                save_layers(a.layers, layers, meta)
            if a.psd:
                save_psd(target.with_name(f"{name}_layers.psd"), rgb, layers, meta)
            if a.mask:
                Image.fromarray(to_int(layers["mask"], 8)).save(target.with_name(f"{name}_mask.png"))
            # The finished photo appears last and whole, so an interrupted batch can resume.
            partial = target.with_name(f"{name}_partial{target.suffix}")
            save(partial, result, bits, meta)
            os.replace(partial, target)
            print(f"{label}: done", flush=True)
        except Exception as error:  # keep a batch going when one photo is bad
            problems.append(f"{photo.name}: {error}")
            print(f"{label}: failed, {error}", flush=True)
    finder.close()
    print(f"Finished {len(todo) - len(problems)} of {len(todo)}")
    for problem in problems:
        print(f"  not retouched - {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
