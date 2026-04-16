from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple


BBox = Tuple[int, int, int, int]


@dataclass
class SliceRegion:
    region_id: int
    bbox: BBox

    @property
    def width(self) -> int:
        return max(1, self.bbox[2] - self.bbox[0])

    @property
    def height(self) -> int:
        return max(1, self.bbox[3] - self.bbox[1])

    def move(self, dx: int, dy: int, image_size: tuple[int, int]) -> None:
        x1, y1, x2, y2 = self.bbox
        width = self.width
        height = self.height
        max_x = image_size[0] - width
        max_y = image_size[1] - height
        nx1 = min(max(0, x1 + dx), max(0, max_x))
        ny1 = min(max(0, y1 + dy), max(0, max_y))
        self.bbox = (nx1, ny1, nx1 + width, ny1 + height)

    def resize(
        self,
        handle: str,
        dx: int,
        dy: int,
        image_size: tuple[int, int],
        min_size: int = 8,
    ) -> None:
        x1, y1, x2, y2 = self.bbox
        max_w, max_h = image_size

        if "w" in handle:
            x1 = min(max(0, x1 + dx), x2 - min_size)
        if "e" in handle:
            x2 = max(min(max_w, x2 + dx), x1 + min_size)
        if "n" in handle:
            y1 = min(max(0, y1 + dy), y2 - min_size)
        if "s" in handle:
            y2 = max(min(max_h, y2 + dy), y1 + min_size)

        self.bbox = (x1, y1, x2, y2)
