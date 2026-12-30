import time

import numpy as np

from pilot.act import screen
from pilot.act.recorder import ScreenRecorder


def test_records_and_keeps_the_newest(monkeypatch, tmp_path):
    monkeypatch.setattr(screen, "raw_grab", lambda: np.full((700, 1200, 3), (200, 30, 30), np.int32))
    for k in range(12):
        (tmp_path / f"2020010{k:02d}_x.mp4").write_bytes(b"")
    with ScreenRecorder("ite", str(tmp_path), fps=20) as r:
        while r.frames < 3:
            time.sleep(0.05)
    import cv2

    ok, frame = cv2.VideoCapture(r.path).read()
    assert ok and frame.shape == (700, 1200, 3) and frame[..., 2].mean() > 150 > frame[..., 0].mean()
    assert r.frames and len(list(tmp_path.iterdir())) == ScreenRecorder.KEEP
