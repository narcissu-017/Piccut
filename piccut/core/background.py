from __future__ import annotations

from collections import deque
from functools import lru_cache
from pathlib import Path
import os
from typing import Literal

import cv2
import numpy as np
from PIL import Image


BackgroundMode = Literal["none", "auto", "white", "black", "corner"]
DetectionScheme = Literal["classic", "grabcut"]

MODEL_CACHE_DIR = Path(__file__).resolve().parents[2] / ".model_cache"
SMART_MODEL_CKPT = MODEL_CACHE_DIR / "ckpt_fast.pth"
SMART_CLASSIC_TOLERANCE = 36
SMART_BACKEND_STATUS = "uninitialized"
SMART_BACKEND_DETAIL = ""


def detect_background_color(image: Image.Image) -> tuple[int, int, int]:
    rgb = np.asarray(image.convert("RGB"))
    h, w = rgb.shape[:2]

    band = max(2, min(h, w) // 40)
    samples = np.concatenate(
        [
            rgb[:band, :, :].reshape(-1, 3),
            rgb[-band:, :, :].reshape(-1, 3),
            rgb[:, :band, :].reshape(-1, 3),
            rgb[:, -band:, :].reshape(-1, 3),
        ],
        axis=0,
    )
    median = np.median(samples, axis=0)
    return tuple(int(v) for v in median)


def resolve_background_color(
    image: Image.Image,
    mode: BackgroundMode,
) -> tuple[int, int, int] | None:
    if mode == "white":
        return (255, 255, 255)
    if mode == "black":
        return (0, 0, 0)
    if mode in {"auto", "corner", "none"}:
        return detect_background_color(image)
    return None


def color_distance(rgb: np.ndarray, color: tuple[int, int, int]) -> np.ndarray:
    return np.sqrt(np.sum((rgb.astype(np.float32) - np.array(color, dtype=np.float32)) ** 2, axis=2))


def build_background_mask(
    image: Image.Image,
    mode: BackgroundMode,
    tolerance: int,
    level: str = "enhanced",
) -> tuple[np.ndarray, tuple[int, int, int] | None]:
    rgba = np.asarray(image.convert("RGBA"))
    alpha = rgba[:, :, 3]
    rgb = rgba[:, :, :3]

    if np.any(alpha < 255):
        return (alpha == 0).astype(np.uint8) * 255, None

    bg_color = resolve_background_color(image, mode)
    if bg_color is None:
        return np.zeros((rgba.shape[0], rgba.shape[1]), dtype=np.uint8), None

    tolerance_boost = {"normal": 0, "enhanced": 10, "aggressive": 22}.get(level, 10)
    distance = color_distance(rgb, bg_color)
    candidate = distance <= float(max(4, tolerance + tolerance_boost))

    h, w = candidate.shape
    visited = np.zeros((h, w), dtype=bool)
    background = np.zeros((h, w), dtype=np.uint8)
    queue: deque[tuple[int, int]] = deque()

    def push_if_candidate(x: int, y: int) -> None:
        if 0 <= x < w and 0 <= y < h and candidate[y, x] and not visited[y, x]:
            visited[y, x] = True
            queue.append((x, y))

    for x in range(w):
        push_if_candidate(x, 0)
        push_if_candidate(x, h - 1)
    for y in range(h):
        push_if_candidate(0, y)
        push_if_candidate(w - 1, y)

    while queue:
        x, y = queue.popleft()
        background[y, x] = 255
        push_if_candidate(x - 1, y)
        push_if_candidate(x + 1, y)
        push_if_candidate(x, y - 1)
        push_if_candidate(x, y + 1)

    kernel = np.ones((3, 3), np.uint8)
    background = cv2.morphologyEx(background, cv2.MORPH_OPEN, kernel)
    if level in {"enhanced", "aggressive"}:
        background = cv2.morphologyEx(background, cv2.MORPH_DILATE, kernel)
    if level == "aggressive":
        background = cv2.GaussianBlur(background, (0, 0), sigmaX=0.8, sigmaY=0.8)
        background = np.where(background > 24, 255, 0).astype(np.uint8)
    return background, bg_color


def create_foreground_mask(
    image: Image.Image,
    mode: BackgroundMode,
    tolerance: int,
    level: str = "enhanced",
    scheme: DetectionScheme = "classic",
) -> np.ndarray:
    if scheme == "grabcut":
        smart_mask = create_foreground_mask_smart(image, mode)
        if smart_mask is not None:
            return smart_mask

    return create_classic_foreground_mask(image, mode, tolerance, level)


def create_classic_foreground_mask(
    image: Image.Image,
    mode: BackgroundMode,
    tolerance: int,
    level: str = "enhanced",
) -> np.ndarray:
    background, _bg_color = build_background_mask(image, mode, tolerance, level)
    if mode == "none" and np.count_nonzero(background) == 0:
        rgba = np.asarray(image.convert("RGBA"))
        alpha = rgba[:, :, 3]
        if np.any(alpha < 255):
            return (alpha > 0).astype(np.uint8) * 255
        gray = cv2.cvtColor(rgba[:, :, :3], cv2.COLOR_RGB2GRAY)
        _, mask = cv2.threshold(gray, 1, 255, cv2.THRESH_BINARY)
        return mask

    mask = cv2.bitwise_not(background)
    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    return mask


@lru_cache(maxsize=1)
def locate_smart_model_ckpt() -> Path | None:
    candidates = [
        SMART_MODEL_CKPT,
        Path.cwd() / ".model_cache" / "ckpt_fast.pth",
    ]
    env_path = os.environ.get("PICCUT_SMART_MODEL")
    if env_path:
        candidates.insert(0, Path(env_path))
    for path in candidates:
        if path.exists():
            return path
    return None


@lru_cache(maxsize=1)
def get_smart_remover():
    global SMART_BACKEND_STATUS, SMART_BACKEND_DETAIL
    model_path = locate_smart_model_ckpt()
    if model_path is None:
        SMART_BACKEND_STATUS = "missing_model"
        SMART_BACKEND_DETAIL = "ckpt_fast.pth not found"
        print(f"[Piccut] Smart backend unavailable: {SMART_BACKEND_DETAIL}")
        return None
    try:
        os.environ.setdefault("TRANSPARENT_BACKGROUND_FILE_PATH", str(Path(__file__).resolve().parents[2]))
        from transparent_background import Remover

        remover = Remover(mode="fast", device="cpu", ckpt=str(model_path))
        SMART_BACKEND_STATUS = "ready"
        SMART_BACKEND_DETAIL = str(model_path)
        print(f"[Piccut] Smart backend ready: {model_path}")
        return remover
    except Exception as exc:
        SMART_BACKEND_STATUS = "error"
        SMART_BACKEND_DETAIL = repr(exc)
        print(f"[Piccut] Smart backend failed: {SMART_BACKEND_DETAIL}")
        return None


def get_smart_backend_info() -> dict[str, str | bool]:
    remover = get_smart_remover()
    return {
        "available": remover is not None,
        "status": SMART_BACKEND_STATUS,
        "detail": SMART_BACKEND_DETAIL,
    }


def create_foreground_mask_smart(
    image: Image.Image,
    mode: BackgroundMode,
) -> np.ndarray | None:
    alpha = get_smart_alpha(image)
    if alpha is None:
        return None

    classic_mask = create_classic_foreground_mask(image, mode, SMART_CLASSIC_TOLERANCE, "enhanced")
    merged_mask = merge_smart_and_classic_mask(alpha, classic_mask)
    rgb = np.asarray(image.convert("RGBA"))[:, :, :3]
    bg_color = resolve_background_color(image, mode)
    merged_mask = remove_background_like_holes(merged_mask, rgb, bg_color, alpha)
    return merged_mask


def get_smart_alpha(image: Image.Image) -> np.ndarray | None:
    rgba = np.asarray(image.convert("RGBA"))
    if np.any(rgba[:, :, 3] < 255):
        return rgba[:, :, 3]

    remover = get_smart_remover()
    if remover is None:
        return None

    try:
        output = remover.process(image.convert("RGB"), type="rgba")
    except Exception:
        return None

    alpha = np.asarray(output.convert("RGBA"))[:, :, 3]
    if alpha.max() <= 0:
        return None

    return alpha


def merge_smart_and_classic_mask(
    alpha: np.ndarray,
    classic_mask: np.ndarray,
) -> np.ndarray:
    soft = cv2.GaussianBlur(alpha, (0, 0), sigmaX=0.8, sigmaY=0.8)
    smart_soft = soft >= 18
    smart_core = soft >= 72
    support = cv2.dilate(smart_soft.astype(np.uint8) * 255, np.ones((5, 5), np.uint8), iterations=1) > 0

    component_mask = np.zeros_like(classic_mask)
    count, labels, stats, _ = cv2.connectedComponentsWithStats((classic_mask > 0).astype(np.uint8), connectivity=8)
    for label in range(1, count):
        component = labels == label
        if stats[label, cv2.CC_STAT_AREA] < 12:
            continue
        if np.any(component & support):
            component_mask[component] = 255

    merged = component_mask
    merged[smart_core] = 255
    return cv2.morphologyEx(merged, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))


def suppress_background_like_pixels(
    merged_mask: np.ndarray,
    rgb: np.ndarray,
    bg_color: tuple[int, int, int] | None,
    smart_alpha: np.ndarray,
    tolerance: int = 26,
    alpha_floor: int = 120,
) -> np.ndarray:
    if bg_color is None:
        return merged_mask

    distance = color_distance(rgb, bg_color)
    result = merged_mask.copy()
    result[(distance <= tolerance) & (smart_alpha < alpha_floor)] = 0
    return result


def remove_background_like_holes(
    merged_mask: np.ndarray,
    rgb: np.ndarray,
    bg_color: tuple[int, int, int] | None,
    smart_alpha: np.ndarray,
    tolerance: int = 26,
    alpha_ceiling: int = 150,
    min_area: int = 900,
) -> np.ndarray:
    if bg_color is None:
        return merged_mask

    distance = color_distance(rgb, bg_color)
    candidate = (merged_mask > 0) & (distance <= tolerance) & (smart_alpha < alpha_ceiling)
    if not np.any(candidate):
        return merged_mask

    result = merged_mask.copy()
    count, labels, stats, _ = cv2.connectedComponentsWithStats(candidate.astype(np.uint8), connectivity=8)
    for label in range(1, count):
        area = int(stats[label, cv2.CC_STAT_AREA])
        if area >= min_area:
            result[labels == label] = 0
    return result


def create_foreground_mask_grabcut(
    image: Image.Image,
    mode: BackgroundMode,
) -> np.ndarray:
    rgba = np.asarray(image.convert("RGBA"))
    if np.any(rgba[:, :, 3] < 255):
        return (rgba[:, :, 3] > 0).astype(np.uint8) * 255

    rgb = rgba[:, :, :3]
    h, w = rgb.shape[:2]
    if h < 8 or w < 8:
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        _, mask = cv2.threshold(gray, 1, 255, cv2.THRESH_BINARY)
        return mask

    border = max(3, min(h, w) // 40)
    bg_color = resolve_background_color(image, mode)
    mask = np.full((h, w), cv2.GC_PR_BGD, dtype=np.uint8)
    mask[:border, :] = cv2.GC_BGD
    mask[-border:, :] = cv2.GC_BGD
    mask[:, :border] = cv2.GC_BGD
    mask[:, -border:] = cv2.GC_BGD

    center_margin_x = max(8, w // 8)
    center_margin_y = max(8, h // 8)
    mask[center_margin_y : h - center_margin_y, center_margin_x : w - center_margin_x] = cv2.GC_PR_FGD

    if bg_color is not None:
        distance = color_distance(rgb, bg_color)
        sure_bg = distance <= 24.0
        sure_fg = distance >= 58.0
        edge_band = np.zeros((h, w), dtype=bool)
        edge_band[: border * 2, :] = True
        edge_band[-border * 2 :, :] = True
        edge_band[:, : border * 2] = True
        edge_band[:, -border * 2 :] = True
        mask[sure_bg & edge_band] = cv2.GC_BGD
        mask[sure_fg & ~edge_band] = cv2.GC_PR_FGD

    rect = (
        max(1, border),
        max(1, border),
        max(2, w - border * 2),
        max(2, h - border * 2),
    )
    bgd_model = np.zeros((1, 65), np.float64)
    fgd_model = np.zeros((1, 65), np.float64)

    try:
        cv2.grabCut(rgb, mask, rect, bgd_model, fgd_model, 5, cv2.GC_INIT_WITH_MASK)
    except Exception:
        mask = np.zeros((h, w), np.uint8)
        cv2.grabCut(rgb, mask, rect, bgd_model, fgd_model, 5, cv2.GC_INIT_WITH_RECT)

    fg = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    kernel = np.ones((3, 3), np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, kernel)
    fg = cv2.dilate(fg, kernel, iterations=1)
    return fg


def feather_alpha(mask: np.ndarray) -> np.ndarray:
    blurred = cv2.GaussianBlur(mask, (0, 0), sigmaX=1.1, sigmaY=1.1)
    return np.where(mask > 0, np.maximum(mask, blurred), 0).astype(np.uint8)


def finalize_alpha(alpha: np.ndarray, level: str) -> np.ndarray:
    zero_cutoff = {"normal": 12, "enhanced": 22, "aggressive": 34}.get(level, 22)
    full_cutoff = {"normal": 245, "enhanced": 238, "aggressive": 230}.get(level, 238)
    result = alpha.copy()
    result[result <= zero_cutoff] = 0
    result[result >= full_cutoff] = 255
    return result.astype(np.uint8)


def trim_near_background_residue(
    rgb: np.ndarray,
    alpha: np.ndarray,
    bg_color: tuple[int, int, int] | None,
    tolerance: int,
    level: str,
) -> np.ndarray:
    if bg_color is None or level == "normal":
        return alpha
    distance = color_distance(rgb, bg_color)
    limit = tolerance + (14 if level == "enhanced" else 26)
    weak_foreground = (distance < limit) & (alpha < (210 if level == "enhanced" else 235))
    alpha = alpha.copy()
    alpha[weak_foreground] = np.maximum(0, alpha[weak_foreground] - (50 if level == "enhanced" else 90))
    return alpha.astype(np.uint8)


def remove_edge_residue(
    rgb: np.ndarray,
    alpha: np.ndarray,
    bg_color: tuple[int, int, int] | None,
    tolerance: int,
    level: str,
) -> np.ndarray:
    if bg_color is None:
        return alpha

    distance = color_distance(rgb, bg_color)
    transparent = (alpha == 0).astype(np.uint8) * 255
    kernel = np.ones((3, 3), np.uint8)
    border_band = cv2.dilate(transparent, kernel, iterations=1) > 0

    cutoff = tolerance + {"normal": 10, "enhanced": 18, "aggressive": 28}.get(level, 18)
    if level == "normal":
        residue = border_band & (distance <= cutoff) & (alpha < 255)
    else:
        residue = border_band & (distance <= cutoff)

    result = alpha.copy()
    result[residue] = 0
    return result.astype(np.uint8)


def decontaminate_edges(
    rgb: np.ndarray,
    alpha: np.ndarray,
    bg_color: tuple[int, int, int] | None,
) -> np.ndarray:
    if bg_color is None:
        return rgb

    alpha_f = np.clip(alpha.astype(np.float32) / 255.0, 1e-5, 1.0)
    bg = np.array(bg_color, dtype=np.float32).reshape(1, 1, 3)
    corrected = (rgb.astype(np.float32) - bg * (1.0 - alpha_f[:, :, None])) / alpha_f[:, :, None]
    corrected = np.clip(corrected, 0, 255)
    corrected[alpha == 255] = rgb[alpha == 255]
    return corrected.astype(np.uint8)


def recolor_translucent_edges(
    rgb: np.ndarray,
    alpha: np.ndarray,
) -> np.ndarray:
    solid = alpha >= 220
    edge = (alpha > 0) & (alpha < 220)
    if not np.any(solid) or not np.any(edge):
        return rgb

    labels = np.zeros(alpha.shape, dtype=np.int32)
    cv2.distanceTransformWithLabels(
        (~solid).astype(np.uint8),
        cv2.DIST_L2,
        5,
        labels=labels,
        labelType=cv2.DIST_LABEL_PIXEL,
    )
    ys, xs = np.where(solid)
    if ys.size == 0:
        return rgb

    solid_colors = rgb[ys, xs]
    edge_y, edge_x = np.where(edge)
    flat_labels = labels[edge] - 1
    valid = (flat_labels >= 0) & (flat_labels < len(solid_colors))
    if not np.any(valid):
        return rgb

    result = rgb.copy()
    result[edge_y[valid], edge_x[valid]] = solid_colors[flat_labels[valid]]
    return result


def clear_connected_background_residue(
    rgb: np.ndarray,
    alpha: np.ndarray,
    bg_color: tuple[int, int, int] | None,
    tolerance: int = 24,
) -> np.ndarray:
    if bg_color is None:
        return alpha

    distance = color_distance(rgb, bg_color)
    candidate = distance <= tolerance
    transparent = alpha == 0
    if not np.any(candidate):
        return alpha

    h, w = alpha.shape
    visited = np.zeros((h, w), dtype=bool)
    queue: deque[tuple[int, int]] = deque()

    def push(x: int, y: int) -> None:
        if 0 <= x < w and 0 <= y < h and not visited[y, x] and (transparent[y, x] or candidate[y, x]):
            visited[y, x] = True
            queue.append((x, y))

    for x in range(w):
        push(x, 0)
        push(x, h - 1)
    for y in range(h):
        push(0, y)
        push(w - 1, y)

    while queue:
        x, y = queue.popleft()
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h and not visited[ny, nx] and (transparent[ny, nx] or candidate[ny, nx]):
                visited[ny, nx] = True
                queue.append((nx, ny))

    result = alpha.copy()
    result[visited & candidate] = 0
    return result


def restore_enclosed_light_details(
    rgb: np.ndarray,
    alpha: np.ndarray,
    bg_color: tuple[int, int, int] | None,
    tolerance: int = 26,
    min_area: int = 24,
    max_area: int = 850,
) -> np.ndarray:
    if bg_color is None:
        return alpha

    distance = color_distance(rgb, bg_color)
    candidate = ((alpha == 0) & (distance <= tolerance)).astype(np.uint8)
    if not np.any(candidate):
        return alpha

    result = alpha.copy()
    h, w = alpha.shape
    count, labels, stats, _ = cv2.connectedComponentsWithStats(candidate, connectivity=8)
    kernel = np.ones((3, 3), np.uint8)

    for label in range(1, count):
        area = int(stats[label, cv2.CC_STAT_AREA])
        if area < min_area or area > max_area:
            continue

        x = int(stats[label, cv2.CC_STAT_LEFT])
        y = int(stats[label, cv2.CC_STAT_TOP])
        cw = int(stats[label, cv2.CC_STAT_WIDTH])
        ch = int(stats[label, cv2.CC_STAT_HEIGHT])
        if x == 0 or y == 0 or x + cw >= w or y + ch >= h:
            continue

        component = labels == label
        ring = cv2.dilate(component.astype(np.uint8) * 255, kernel, iterations=1) > 0
        ring = ring & ~component
        if not np.any(ring):
            continue

        ring_rgb = rgb[ring].astype(np.float32)
        ring_luma = float((0.299 * ring_rgb[:, 0] + 0.587 * ring_rgb[:, 1] + 0.114 * ring_rgb[:, 2]).mean())
        ring_bg_dist = float(color_distance(rgb, bg_color)[ring].mean())
        if ring_luma <= 210 and ring_bg_dist >= tolerance + 50:
            result[component] = 255

    return result


def strengthen_mask_interior(
    alpha: np.ndarray,
    merged_mask: np.ndarray,
) -> np.ndarray:
    dist = cv2.distanceTransform((merged_mask > 0).astype(np.uint8), cv2.DIST_L2, 5)
    result = alpha.copy()
    result[dist >= 2.0] = np.maximum(result[dist >= 2.0], 220)
    result[dist >= 4.0] = 255
    result[merged_mask == 0] = 0
    return result


def remove_background(
    image: Image.Image,
    mode: BackgroundMode,
    tolerance: int,
    level: str = "enhanced",
    scheme: DetectionScheme = "classic",
) -> Image.Image:
    rgba = np.asarray(image.convert("RGBA")).copy()
    if mode == "none":
        return Image.fromarray(rgba, mode="RGBA")

    if scheme == "grabcut":
        smart_output = remove_background_smart(image, mode)
        if smart_output is not None:
            return smart_output

    background_mask, bg_color = build_background_mask(image, mode, tolerance, level)
    alpha = cv2.bitwise_not(background_mask)
    alpha = trim_near_background_residue(rgba[:, :, :3], alpha, bg_color, tolerance, level)
    alpha = feather_alpha(alpha)
    alpha = finalize_alpha(alpha, level)
    alpha[background_mask > 0] = 0
    alpha = remove_edge_residue(rgba[:, :, :3], alpha, bg_color, tolerance, level)
    rgba[:, :, :3] = decontaminate_edges(rgba[:, :, :3], alpha, bg_color)
    rgba[:, :, 3] = alpha
    return Image.fromarray(rgba, mode="RGBA")


def remove_background_smart(
    image: Image.Image,
    mode: BackgroundMode,
) -> Image.Image | None:
    alpha = get_smart_alpha(image)
    if alpha is None:
        return None

    rgba = np.asarray(image.convert("RGBA")).copy()
    if alpha.max() <= 0:
        return None

    classic_mask = create_classic_foreground_mask(image, mode, SMART_CLASSIC_TOLERANCE, "enhanced")
    merged_mask = merge_smart_and_classic_mask(alpha, classic_mask)
    bg_color = resolve_background_color(image, mode)
    merged_mask = remove_background_like_holes(merged_mask, rgba[:, :, :3], bg_color, alpha)
    alpha = np.maximum(alpha, (merged_mask.astype(np.uint16) * 140 // 255).astype(np.uint8))
    alpha = strengthen_mask_interior(alpha, merged_mask)
    alpha = feather_alpha(alpha)
    alpha = finalize_alpha(alpha, "enhanced")
    alpha[merged_mask == 0] = 0
    alpha = clear_connected_background_residue(rgba[:, :, :3], alpha, bg_color, tolerance=26)
    alpha = restore_enclosed_light_details(rgba[:, :, :3], alpha, bg_color, tolerance=26)
    rgba[:, :, :3] = recolor_translucent_edges(rgba[:, :, :3], alpha)
    rgba[:, :, 3] = alpha
    return Image.fromarray(rgba, mode="RGBA")
