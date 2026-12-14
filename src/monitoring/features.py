"""Privacy-preserving image descriptors used for data-drift monitoring.

Only a handful of scalar statistics and a 16-bin intensity histogram are kept; the pixels never leave the request.
All values describe the pixels of the *received 8-bit image* (grayscale intensity 0-255). For PVF-10 thermal crops
they are NOT calibrated temperatures: the crops are colour-mapped 8-bit renderings.
"""

import io

import numpy as np
from PIL import Image, PngImagePlugin

FEATURES = (
    "width", "height", "aspect_ratio", "brightness_mean", "contrast_std", "dynamic_range", "entropy", "sharpness",
    "mean_red", "mean_green", "mean_blue",
)
HIST_BINS = 16
MAX_SIDE = 256  # statistics are computed on a bounded thumbnail so cost does not depend on the upload size


def describe(image: Image.Image, width: int | None = None, height: int | None = None) -> dict:
    """Feature dictionary of a PIL image. ``width``/``height`` are the original dimensions when ``image`` is a thumbnail."""
    original_w, original_h = width or image.width, height or image.height
    rgb = image.convert("RGB")
    rgb.thumbnail((MAX_SIDE, MAX_SIDE))
    pixels = np.asarray(rgb, dtype=np.float32)
    gray = pixels @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    histogram, _ = np.histogram(gray, bins=HIST_BINS, range=(0, 255))
    proportions = histogram / max(histogram.sum(), 1)
    fine, _ = np.histogram(gray, bins=64, range=(0, 255))
    fine = fine[fine > 0] / fine.sum()
    laplacian = (
        -4 * gray[1:-1, 1:-1] + gray[:-2, 1:-1] + gray[2:, 1:-1] + gray[1:-1, :-2] + gray[1:-1, 2:]
        if min(gray.shape) > 2 else np.zeros((1, 1), dtype=np.float32)
    )
    low, high = np.percentile(gray, [5, 95])
    return {
        "width": int(original_w), "height": int(original_h), "aspect_ratio": round(original_w / max(original_h, 1), 4),
        "brightness_mean": round(float(gray.mean()), 4), "contrast_std": round(float(gray.std()), 4),
        "dynamic_range": round(float(high - low), 4), "entropy": round(float(-(fine * np.log2(fine)).sum()), 4),
        "sharpness": round(float(laplacian.var()), 4),
        "mean_red": round(float(pixels[..., 0].mean()), 4), "mean_green": round(float(pixels[..., 1].mean()), 4),
        "mean_blue": round(float(pixels[..., 2].mean()), 4),
        "hist": [round(float(v), 5) for v in proportions],
    }


def describe_bytes(data: bytes, width: int | None = None, height: int | None = None) -> dict:
    """Descriptors of the PNG preview produced by the API. Uses the built-in PNG decoder directly (never ``Image.open``,
    which Ultralytics patches to try optional plugins), like the upload path does."""
    with PngImagePlugin.PngImageFile(io.BytesIO(data)) as image:
        image.load()
        return describe(image, width, height)


def describe_path(path) -> dict:
    with Image.open(path) as image:
        image.load()
        return describe(image)
