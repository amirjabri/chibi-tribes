Pyxel in one card: `import pyxel`.
Boot: `pyxel.init(160, 120, title="lab")`, then `pyxel.run(update, draw)`.
Run only when a lab says so — the coach notebook shows code, Sprint 3 launches it.
Colours: `pyxel.cls(0)` clears, `pyxel.rect(x, y, w, h, col)`, `pyxel.circ(x, y, r, col)`.
Sprites: `pyxel.blt(x, y, img, u, v, w, h)` draws a tile from image bank `img`.
Input: `pyxel.btn(pyxel.KEY_RIGHT)`, `pyxel.btnp(pyxel.KEY_SPACE)` (pressed this frame).
Time: `pyxel.frame_count` counts frames; `pyxel.FPS` is the target rate.
State lives in module-level variables, changed in `update()`, drawn in `draw()`.
Movement: `sx += dx` then clamp with `if sx > 150: sx = 150`.
Predict the next frame's x before you run it.
