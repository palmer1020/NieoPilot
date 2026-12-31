import numpy as np

from pilot.see import colors


def frame(box, name):
    a = np.zeros((700, 1200, 3), dtype=np.uint8)
    x0, y0, x1, y1 = box
    a[y0:y1, x0:x1] = colors.PAL[name]
    return a


def test_every_pet_color_is_in_palette():
    assert set(colors.PET_COLORS.values()) <= set(colors.PAL)


def test_known_pets():
    assert colors.pet_color(416) == "青"
    assert colors.pet_color(122) == "亮紫"
    assert colors.pet_color(312) == "墨绿"
    assert colors.pet_color(-1) is None


def test_reads_every_color_on_both_sides():
    for name in colors.PAL:
        assert colors.enemy_color(frame(colors.ENEMY_BOX, name)) == name
        assert colors.own_color(frame(colors.OWN_BOX, name)) == name


def test_mixed_avatar_is_not_guessed():
    a = frame(colors.ENEMY_BOX, "红")
    x0, y0, x1, _ = colors.ENEMY_BOX
    a[y0:y0 + 40, x0:x1] = colors.PAL["绿"]
    assert colors.enemy_color(a) is None


def test_stable_needs_two_same_frames():
    frames = iter([frame(colors.ENEMY_BOX, n) for n in ("红", "橙", "橙")])
    assert colors.enemy_color_stable(lambda: next(frames))[0] == "橙"
