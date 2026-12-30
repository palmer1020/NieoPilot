# pilot：干净版

新代码都放在这里。旧代码在 `core/`，只当参考，这里不引用它。

| 文件夹 | 管什么 |
|---|---|
| `base/` | 路径、时间、停止、点位、屏幕、多开、窗口、截图、点击、游戏日志，`game.py` 把它们合在一起 |
| `see/` | 从画面认东西：颜色码、面板、弹框 |
| `act/` | 登录、走路、背包、关弹框 |
| `battle/` | 唯一的一套对战 |
| `modes/` | 双塔、尼奥、日常等模式 |
| `run/` | 排班、守护、启动命令 |
| `data/` | 颜色表、地图、区域这些数据 |

规矩：

1. 上层可以用下层，下层不能用上层。顺序是 `base` → `see` → `act` → `battle` → `modes` → `run`。
2. 不引用旧的 `core/`、`gui/`、`swf/`、`tools/` 和根目录的 `config.py`。
3. 点位、颜色表、名单、地图属性写进 `data/`。只有一个函数用的探针框，写在那个函数旁边。

前两条由 `tests/pilot/test_layers.py` 自动检查。

## 共用函数

各模式只从这里引用，不写第二份。函数保留原来的名字。

| 模块 | 函数 |
|---|---|
| `act/screen.py` | `grab` `click` `ck` `say` `save` `wait` `wait_box_change` `ui_stable` `last_map` `reader` `game` |
| `see/probes.py` | `mean_rgb` `px` `near` `diff` `btn` `tpl` `match` `find` |
| `see/dialogs.py` | `dialog_kind` `classify` `dlg` `two_btn` `two2_btn` `victory_open` `person_panel_open` `loading_open` 和按钮坐标 |
| `act/dialogs.py` | `handle_dialogs` `clear_dialogs` `GlobalDialogGuard` |
| `act/walk.py` | `xxabb` `crazy_click` `goto_click` `walk` `map_ready` `goto_planet` `goto_other_galaxy` |
| `act/bag.py` | `open_bag` `bag_to` `bag_ok` `slot_colors` `recover_colors` `set_first` `follow` `prep_pets` `heal_page1` |
| `act/login.py` | `refresh_to_shield` `login_only` `reconnect` `mode_start` `nier_restart_due` |
| `act/bonus.py` | `bonus_open` `bonus_hold` |
| `see/maps.py` | `load_map_attr` `load_stand_ok` `map_pt` `map_probe` |
| `see/battle_view.py` | `battle_frame` `in_battle_panel` `dead_panel` `countdown` `round_probe` `own_dead` `own_hp` `enemy_hp` `skill_states` `scan_capsule_slots` `find_item` 和各面板的 `..._panel_open` |
| `battle/wild_fight.py` | `WildFight`（`run` `battle_loop` `skill` `capsule` `switch_to` `pp_potion` `big_potion` `escape`）`escape_flow` |
| `battle/rules.py` | `plan_for` `capsule_order_for` `rare_species_now` `check_gacha_trigger` 和名单 |
| `modes/new_nieo_loop.py` | `NewNieoLoop` `run_home` |
| `modes/ite.py` | `run_ite` |
| `modes/resource.py` | `run_resource` |
| `modes/nieo_stats.py` | `record` `report`（`python -m pilot.modes.nieo_stats 1230 main` 看某一晚） |
| `modes/find_spots.py` | `find_spots`：给没有数据的图找刷新点 |
| `base/stop.py` | `check_stop` `Stopped` `stop_file` |

- `ck("新系统.地图")` 点具名点位，位置在 `data/points/新系统.json`。
- 进图判断先 `log = reader()` 再点击，之后 `log.wait_map(图号, 秒数)`。
- 小图放 `data/templates/`。缺图时 `match` 当作没出现，并提醒一次。

## 对战和野外怎么跑

先开好游戏并登录，再运行 `python -m pilot.run.wild look`。它只看不点，告诉你画面认成了什么。
其他命令写在 `pilot/run/wild.py` 开头。要停就在根目录建一个 `STOP_NIEO` 文件。

新模式要打架时继承 `WildFight`，只写「这一回合做什么」，传给 `battle_loop`；数回合、换阵亡的精灵、判断打完都不用再写。
新加一张野外图只改 `data/maps/` 里的数据。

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

登录还要两种在本机截的小图，放在 `pilot/local/`，也不会被提交。没有就不点，登录算失败：

- `accounts/main.png`：选账号页上，本号卡片顶部的米米号那一小块
- `server_digit_3.png`：选服务器页上的编号「3」

`uids` 用来在多开时认出哪个窗口是哪个号。`screens` 不写就按屏幕数量自动分。
