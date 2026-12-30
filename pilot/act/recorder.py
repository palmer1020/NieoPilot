"""录像：后台按帧率截游戏画面，写成 mp4。"""
import os
import threading
import time

from pilot.act import screen
from pilot.base.stop import Stopped, instance


class ScreenRecorder:
    """with ScreenRecorder("ite", 文件夹): 里面一直在录。录不成只说一声，不影响正在跑的模式。"""

    KEEP = 10               # 文件夹里只留最近几段

    def __init__(self, name: str, out_dir: str, fps: int = 4):
        self.dir, self.fps = out_dir, fps
        self.path = os.path.join(out_dir, f"{time.strftime('%Y%m%d_%H%M%S')}_{name}_{instance()}.mp4")
        self.frames = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="Recorder", daemon=True)

    def __enter__(self) -> "ScreenRecorder":
        self._thread.start()
        return self

    def __exit__(self, *_) -> None:
        self._stop.set()
        self._thread.join(5)
        screen.say(f"录像 {self.path}（{self.frames} 帧）")

    def _run(self) -> None:
        try:
            import cv2

            os.makedirs(self.dir, exist_ok=True)
            old = sorted(f for f in os.listdir(self.dir) if f.endswith(".mp4"))[:-(self.KEEP - 1)]
            for f in old:
                os.remove(os.path.join(self.dir, f))
            video = cv2.VideoWriter(self.path, cv2.VideoWriter_fourcc(*"mp4v"), self.fps, (1200, 700))
        except (ImportError, OSError) as e:
            screen.say(f"录不了像：{e}")
            return
        try:
            while not self._stop.wait(1 / self.fps):
                try:
                    a = screen.raw_grab()
                except Stopped:
                    return
                except Exception:       # 刷新重启时窗口会没有，等它回来
                    continue
                video.write(a[..., ::-1].astype("uint8").copy())
                self.frames += 1
        finally:
            video.release()
