from __future__ import annotations

from statistics import median
from typing import Iterable

import cv2
import numpy as np
from PIL import Image

from piccut.core.background import BackgroundMode, DetectionScheme, create_foreground_mask
from piccut.models import SliceRegion


def group_into_rows(boxes: list[tuple[int, int, int, int]]) -> list[list[tuple[int, int, int, int]]]:
    if not boxes:
        return []

    heights = [box[3] - box[1] for box in boxes]
    row_threshold = max(12, int(median(heights) * 0.45))

    rows: list[list[tuple[int, int, int, int]]] = []
    sorted_boxes = sorted(boxes, key=lambda item: (item[1], item[0]))
    for box in sorted_boxes:
        x1, y1, x2, y2 = box
        center_y = (y1 + y2) // 2
        placed = False
        for row in rows:
            row_centers = [((item[1] + item[3]) // 2) for item in row]
            row_center = int(sum(row_centers) / len(row_centers))
            row_bottom = max(item[3] for item in row)
            overlap = min(y2, row_bottom) - max(y1, min(item[1] for item in row))
            if abs(center_y - row_center) <= row_threshold or overlap > row_threshold:
                row.append(box)
                placed = True
                break
        if not placed:
            rows.append([box])
    return rows


def sort_regions(boxes: Iterable[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    grouped = group_into_rows(list(boxes))
    grouped.sort(key=lambda row: min(item[1] for item in row))
    ordered: list[tuple[int, int, int, int]] = []
    for row in grouped:
        row.sort(key=lambda item: (item[0], item[1]))
        ordered.extend(row)
    return ordered


def bbox_distance(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> tuple[int, int]:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    dx = max(0, max(ax1 - bx2, bx1 - ax2))
    dy = max(0, max(ay1 - by2, by1 - ay2))
    return dx, dy


def merge_bbox(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def find_regions_from_transparent_alpha(image: Image.Image) -> list[SliceRegion]:
    rgba = np.asarray(image.convert("RGBA"))
    alpha = (rgba[:, :, 3] > 0).astype(np.uint8)
    if not np.any(alpha):
        return []

    image_w, image_h = image.size
    count, labels, stats, _ = cv2.connectedComponentsWithStats(alpha, connectivity=8)

    components: list[dict[str, int | tuple[int, int, int, int]]] = []
    for idx in range(1, count):
        x = int(stats[idx, cv2.CC_STAT_LEFT])
        y = int(stats[idx, cv2.CC_STAT_TOP])
        w = int(stats[idx, cv2.CC_STAT_WIDTH])
        h = int(stats[idx, cv2.CC_STAT_HEIGHT])
        area = int(stats[idx, cv2.CC_STAT_AREA])
        if area <= 1:
            continue
        components.append({"bbox": (x, y, x + w, y + h), "area": area, "width": w, "height": h})

    text_like = [
        comp for comp in components
        if int(comp["area"]) <= 40
        and int(comp["width"]) <= 16
        and int(comp["height"]) <= 16
        and comp["bbox"][0] >= int(image_w * 0.72)
        and comp["bbox"][1] >= int(image_h * 0.72)
    ]
    ignore_rect: tuple[int, int, int, int] | None = None
    if len(text_like) >= 24:
        ignore_rect = (
            min(int(comp["bbox"][0]) for comp in text_like) - 6,
            min(int(comp["bbox"][1]) for comp in text_like) - 6,
            max(int(comp["bbox"][2]) for comp in text_like) + 6,
            max(int(comp["bbox"][3]) for comp in text_like) + 6,
        )

    def in_ignore_rect(bbox: tuple[int, int, int, int]) -> bool:
        if ignore_rect is None:
            return False
        return bbox[0] >= ignore_rect[0] and bbox[1] >= ignore_rect[1] and bbox[2] <= ignore_rect[2] and bbox[3] <= ignore_rect[3]

    seeds = [comp for comp in components if int(comp["area"]) >= 20 and not in_ignore_rect(comp["bbox"])]
    scraps = [comp for comp in components if int(comp["area"]) < 20 and not in_ignore_rect(comp["bbox"])]

    regions = [{"bbox": tuple(comp["bbox"]), "area": int(comp["area"])} for comp in seeds]

    for comp in scraps:
        bbox = tuple(comp["bbox"])
        best_idx: int | None = None
        best_score: tuple[int, int] | None = None
        for idx, region in enumerate(regions):
            dx, dy = bbox_distance(bbox, region["bbox"])
            if dx <= 10 and dy <= 10:
                score = (dx + dy, max(dx, dy))
                if best_score is None or score < best_score:
                    best_idx = idx
                    best_score = score
        if best_idx is not None:
            regions[best_idx]["bbox"] = merge_bbox(regions[best_idx]["bbox"], bbox)
            regions[best_idx]["area"] += int(comp["area"])

    filtered_boxes = [
        tuple(region["bbox"])
        for region in regions
        if int(region["area"]) >= 20 and not in_ignore_rect(tuple(region["bbox"]))
    ]
    return [SliceRegion(region_id=index + 1, bbox=box) for index, box in enumerate(sort_regions(filtered_boxes))]


def find_regions(
    image: Image.Image,
    background_mode: BackgroundMode,
    tolerance: int,
    min_area: int | None = None,
    scheme: DetectionScheme = "classic",
) -> list[SliceRegion]:
    rgba = np.asarray(image.convert("RGBA"))
    alpha = rgba[:, :, 3]
    if np.any(alpha == 0) and np.any(alpha == 255):
        transparent_regions = find_regions_from_transparent_alpha(image)
        if transparent_regions:
            return transparent_regions

    if min_area is None:
        min_area = max(400, int((image.size[0] * image.size[1]) * 0.00006))

    mask = create_foreground_mask(image, background_mode, tolerance, "enhanced", scheme)
    kernel = np.ones((3, 3), np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    mask = cv2.dilate(mask, kernel, iterations=1)

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes: list[tuple[int, int, int, int]] = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if w * h < min_area:
            continue
        boxes.append((x, y, x + w, y + h))

    return [
        SliceRegion(region_id=index + 1, bbox=box)
        for index, box in enumerate(sort_regions(boxes))
    ]
