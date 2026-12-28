"""A 4-frame pixel-art pelican on a bicycle, written with nothing but stdlib.

``zlib`` and ``struct`` are enough to write a PNG, so this module needs no
Pillow — which matters because it must also run inside UPBGE's bundled Python.

The sheet is **256 x 64**: four 64 x 64 frames side by side, facing ``+X``,
transparent everywhere outside the silhouette so the EEVEE alpha cutout in the
scene builder casts a crisp pelican-on-bicycle shadow.

    python pelican_sprite_gen.py [output.png]
"""

from __future__ import annotations

import hashlib
import math
import struct
import sys
import zlib
from pathlib import Path

FRAME_SIZE = 64
FRAME_COUNT = 4
SHEET_WIDTH = FRAME_SIZE * FRAME_COUNT
SHEET_HEIGHT = FRAME_SIZE

#: (r, g, b, a) — coastal palette.
PALETTE: dict[str, tuple[int, int, int, int]] = {
    "cream": (247, 243, 232, 255),
    "cream_shade": (214, 206, 190, 255),
    "beak": (247, 168, 46, 255),
    "beak_shade": (206, 126, 28, 255),
    "eye": (26, 24, 30, 255),
    "slate": (86, 96, 112, 255),
    "teal": (26, 148, 148, 255),
    "teal_dark": (16, 96, 100, 255),
    "red": (206, 64, 64, 255),
    "tire": (32, 32, 36, 255),
    "rim": (198, 204, 210, 255),
    "leg": (240, 150, 60, 255),
    "clear": (0, 0, 0, 0),
}

REAR_HUB = (16, 46)
FRONT_HUB = (46, 46)
CRANK = (32, 44)
WHEEL_RADIUS = 11


class Canvas:
    """A tiny RGBA raster with the few primitives pixel art needs."""

    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.rows = [bytearray(bytes(PALETTE["clear"]) * width) for _ in range(height)]

    def px(self, x: int, y: int, colour: tuple[int, int, int, int]) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            offset = x * 4
            self.rows[y][offset : offset + 4] = bytes(colour)

    def rect(self, x0: int, y0: int, x1: int, y1: int, colour: tuple[int, int, int, int]) -> None:
        for y in range(min(y0, y1), max(y0, y1) + 1):
            for x in range(min(x0, x1), max(x0, x1) + 1):
                self.px(x, y, colour)

    def disc(self, cx: float, cy: float, radius: float, colour: tuple[int, int, int, int]) -> None:
        limit = radius * radius
        for y in range(int(cy - radius) - 1, int(cy + radius) + 2):
            for x in range(int(cx - radius) - 1, int(cx + radius) + 2):
                if (x - cx) ** 2 + (y - cy) ** 2 <= limit:
                    self.px(x, y, colour)

    def ring(
        self, cx: float, cy: float, inner: float, outer: float, colour: tuple[int, int, int, int]
    ) -> None:
        inner_sq = inner * inner
        outer_sq = outer * outer
        for y in range(int(cy - outer) - 1, int(cy + outer) + 2):
            for x in range(int(cx - outer) - 1, int(cx + outer) + 2):
                distance_sq = (x - cx) ** 2 + (y - cy) ** 2
                if inner_sq <= distance_sq <= outer_sq:
                    self.px(x, y, colour)

    def ellipse(
        self, cx: float, cy: float, rx: float, ry: float, colour: tuple[int, int, int, int]
    ) -> None:
        for y in range(int(cy - ry) - 1, int(cy + ry) + 2):
            for x in range(int(cx - rx) - 1, int(cx + rx) + 2):
                if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.0:
                    self.px(x, y, colour)

    def line(
        self,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        colour: tuple[int, int, int, int],
        thick: int = 1,
    ) -> None:
        dx = abs(x1 - x0)
        dy = abs(y1 - y0)
        step_x = 1 if x0 < x1 else -1
        step_y = 1 if y0 < y1 else -1
        error = dx - dy
        x, y = x0, y0
        while True:
            for offset in range(thick):
                self.px(x + offset, y + offset, colour)
            if x == x1 and y == y1:
                break
            doubled = 2 * error
            if doubled > -dy:
                error -= dy
                x += step_x
            if doubled < dx:
                error += dx
                y += step_y

    def blit(self, other: "Canvas", x0: int, y0: int) -> None:
        for y in range(other.height):
            for x in range(other.width):
                offset = x * 4
                colour = other.rows[y][offset : offset + 4]
                if any(colour):
                    self.px(x0 + x, y0 + y, tuple(colour))


def _wheel(canvas: Canvas, hub: tuple[int, int], frame: int) -> None:
    """Tyre, rotating spokes and hub. Spokes advance 45 degrees per frame."""
    cx, cy = hub
    canvas.ring(cx, cy, WHEEL_RADIUS - 2, WHEEL_RADIUS, PALETTE["tire"])
    for index in range(4):
        angle = math.radians(frame * 45.0 + index * 45.0)
        dx = math.cos(angle) * (WHEEL_RADIUS - 2)
        dy = math.sin(angle) * (WHEEL_RADIUS - 2)
        canvas.line(
            int(round(cx - dx)),
            int(round(cy - dy)),
            int(round(cx + dx)),
            int(round(cy + dy)),
            PALETTE["rim"],
        )
    canvas.disc(cx, cy, 2.0, PALETTE["tire"])
    canvas.px(cx, cy, PALETTE["rim"])


def _bicycle(canvas: Canvas, frame: int) -> None:
    _wheel(canvas, REAR_HUB, frame)
    _wheel(canvas, FRONT_HUB, frame)
    seat_top = (25, 30)
    fork_top = (45, 28)
    canvas.line(REAR_HUB[0], REAR_HUB[1], seat_top[0], seat_top[1], PALETTE["teal"], thick=2)
    canvas.line(REAR_HUB[0], REAR_HUB[1], CRANK[0], CRANK[1], PALETTE["teal"])
    canvas.line(CRANK[0], CRANK[1], fork_top[0], fork_top[1], PALETTE["teal"], thick=2)
    canvas.line(seat_top[0], seat_top[1], fork_top[0], fork_top[1], PALETTE["teal"])
    canvas.line(fork_top[0], fork_top[1], FRONT_HUB[0], FRONT_HUB[1], PALETTE["red"], thick=2)
    canvas.line(fork_top[0], fork_top[1], 48, 25, PALETTE["slate"])
    canvas.rect(47, 24, 50, 25, PALETTE["slate"])
    canvas.rect(22, 28, 29, 30, PALETTE["slate"])


def _pedals(canvas: Canvas, frame: int) -> tuple[tuple[int, int], tuple[int, int]]:
    angle = math.radians(frame * 90.0 + 15.0)
    arm_x = math.cos(angle) * 6.0
    arm_y = math.sin(angle) * 6.0
    near = (int(round(CRANK[0] + arm_x)), int(round(CRANK[1] + arm_y)))
    far = (int(round(CRANK[0] - arm_x)), int(round(CRANK[1] - arm_y)))
    canvas.line(CRANK[0], CRANK[1], near[0], near[1], PALETTE["teal_dark"])
    canvas.line(CRANK[0], CRANK[1], far[0], far[1], PALETTE["teal_dark"])
    canvas.rect(near[0] - 2, near[1], near[0] + 2, near[1] + 1, PALETTE["slate"])
    canvas.rect(far[0] - 2, far[1], far[0] + 2, far[1] + 1, PALETTE["slate"])
    return near, far


def _pelican(canvas: Canvas, frame: int, near: tuple[int, int], far: tuple[int, int]) -> None:
    """Body, wing, neck, head with a bobbing pouch, and pedalling webbed feet."""
    bob = 1 if frame % 2 else 0
    flutter = -1 if frame in (1, 3) else 0

    # tail feathers
    canvas.line(19, 22, 13, 19, PALETTE["cream"], thick=2)
    canvas.line(19, 25, 14, 24, PALETTE["slate"])

    # body + shading
    canvas.ellipse(30, 24, 11, 8, PALETTE["cream"])
    canvas.ellipse(30, 28, 9, 4, PALETTE["cream_shade"])
    canvas.ellipse(30, 25, 10, 6, PALETTE["cream"])

    # wing (slate tip, flutters by one pixel on odd frames)
    canvas.ellipse(29, 23 + flutter, 8, 4, PALETTE["slate"])
    canvas.ellipse(27, 22 + flutter, 5, 2, PALETTE["cream_shade"])

    # neck: a few discs along a curve from the body up to the head
    for t in range(0, 6):
        ratio = t / 5.0
        nx = int(round(37 + ratio * 6))
        ny = int(round(20 - ratio * 8))
        canvas.disc(nx, ny, 2.6, PALETTE["cream"])

    # head + eye
    canvas.disc(43, 11, 4.2, PALETTE["cream"])
    canvas.rect(44, 9, 45, 10, PALETTE["eye"])

    # bill: upper mandible plus the pouch that bobs one pixel every other frame
    canvas.line(46, 10, 59, 12, PALETTE["beak"], thick=2)
    canvas.ellipse(52, 16 + bob, 6, 4, PALETTE["beak"])
    canvas.ellipse(52, 18 + bob, 5, 2, PALETTE["beak_shade"])
    canvas.px(59, 12, PALETTE["beak_shade"])

    # legs from the body down to the pedals, with webbed feet on the pedals
    for hip, pedal in (((29, 31), near), ((32, 31), far)):
        canvas.line(hip[0], hip[1], pedal[0], pedal[1], PALETTE["leg"], thick=2)
        canvas.rect(pedal[0] - 2, pedal[1] - 1, pedal[0] + 2, pedal[1], PALETTE["leg"])


def render_frame(frame: int) -> Canvas:
    """Draw one 64 x 64 frame (``frame`` in 0..3)."""
    canvas = Canvas(FRAME_SIZE, FRAME_SIZE)
    _bicycle(canvas, frame)
    near, far = _pedals(canvas, frame)
    _pelican(canvas, frame, near, far)
    return canvas


def render_sheet() -> Canvas:
    """Draw the whole 256 x 64 sheet."""
    sheet = Canvas(SHEET_WIDTH, SHEET_HEIGHT)
    for frame in range(FRAME_COUNT):
        sheet.blit(render_frame(frame), frame * FRAME_SIZE, 0)
    return sheet


# ---------------------------------------------------------------------------
# PNG encoding (stdlib only)
# ---------------------------------------------------------------------------


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)


def encode_png(canvas: Canvas) -> bytes:
    """Encode an RGBA canvas as a PNG byte string."""
    header = struct.pack(">IIBBBBB", canvas.width, canvas.height, 8, 6, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes(row) for row in canvas.rows)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(raw, 9))
        + _png_chunk(b"IEND", b"")
    )


def generate_pelican_sheet(output_path: Path | str) -> Path:
    """Render the sheet and write it to ``output_path`` (deterministic bytes)."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(encode_png(render_sheet()))
    return target


def sheet_sha256(output_path: Path | str) -> str:
    """SHA-256 of the written sheet — identical on every machine."""
    return hashlib.sha256(Path(output_path).read_bytes()).hexdigest()


DEFAULT_OUTPUT = Path(__file__).resolve().parent / "assets" / "pelican_bike_sheet.png"


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    target = Path(arguments[0]) if arguments else DEFAULT_OUTPUT
    written = generate_pelican_sheet(target)
    print("wrote %s (%dx%d, sha256=%s)" % (written, SHEET_WIDTH, SHEET_HEIGHT, sheet_sha256(written)[:16]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "Canvas",
    "DEFAULT_OUTPUT",
    "FRAME_COUNT",
    "FRAME_SIZE",
    "PALETTE",
    "SHEET_HEIGHT",
    "SHEET_WIDTH",
    "encode_png",
    "generate_pelican_sheet",
    "render_frame",
    "render_sheet",
    "sheet_sha256",
]
