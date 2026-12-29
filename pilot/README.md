# pilot：干净版

新代码都放在这里。旧代码在 `core/`，只当参考，这里不引用它。

| 文件夹 | 管什么 |
|---|---|
| `base/` | 路径、时间、停止、区域、屏幕、多开、窗口、截图、点击、游戏日志，`game.py` 把它们合在一起 |
| `see/` | 从画面认东西：颜色码、面板、弹框 |
| `act/` | 登录、走路、背包、关弹框 |
| `battle/` | 唯一的一套对战 |
| `modes/` | 双塔、尼奥、日常等模式 |
| `run/` | 排班、守护、启动命令 |
| `data/` | 颜色表、地图、区域这些数据 |

规矩：

1. 上层可以用下层，下层不能用上层。顺序是 `base` → `see` → `act` → `battle` → `modes` → `run`。
2. 不引用旧的 `core/`、`gui/`、`swf/`、`tools/` 和根目录的 `config.py`。
3. 坐标、颜色、名单写进 `data/`，不写死在流程里。

前两条由 `tests/pilot/test_layers.py` 自动检查。

## 跑测试

```
pip install -r pilot/requirements-dev.txt
python -m pytest tests/pilot
```

不需要开游戏，也不需要 Windows。

## 本机配置

每台电脑不同的东西写在 `pilot/local.json`，它不会被提交。三项都可以不写：

```json
{
  "game_path": "C:\\路径\\Nieo.exe",
  "uids": {"main": "大号米米号", "alt": "小号米米号"},
  "screens": {"main": {"pilot": "\\\\.\\DISPLAY1", "game": "\\\\.\\DISPLAY2"}}
}
```

`uids` 用来在多开时认出哪个窗口是哪个号。`screens` 不写就按屏幕数量自动分。
