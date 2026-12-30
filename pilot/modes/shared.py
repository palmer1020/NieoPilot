"""日常类模式共用函数的入口。这里不实现任何东西，只指向各处唯一的那一份。"""
import functools
import importlib
import logging
import sys

SOURCES = {}
for module, names in {
    "pilot.act.screen": "say save grab click ck wait wait_box_change ui_stable last_map reader game",
    "pilot.act.hands": "hover drag type_text paste_text type_digits",
    "pilot.act.storage": "storage_open close_storage sto_first_page bag2_empty_all",
    "pilot.act.interact": "run_step",
    "pilot.see.probes": "diff tpl match btn find",
    "pilot.see.battle_view": "in_battle_panel",
    "pilot.see.dialogs": "dlg two_btn two2_btn robot dialog_kind classify victory_open peak_panel_open two_xy",
    "pilot.act.dialogs": "handle_dialogs clear_dialogs GlobalDialogGuard dialog_guard guard_paused",
    "pilot.act.walk": "xxabb crazy_click goto_click walk map_arrived map_ready open_world_map goto_planet "
                      "goto_other_galaxy",
    "pilot.act.bag": "bag_open open_bag select_slot recover_slot hp_ratios bag_which ensure_bag slot_colors bag_to bag_ok set_first "
                     "prep_pets check_bags heal_page1 follow follow_fish bag2_open close_bag",
    "pilot.act.login": "a_refresh refresh_to_shield reconnect mode_start nier_restart_due kicked back_online",
    "pilot.act.bonus": "bonus_open bonus_hold",
    "pilot.see.maps": "load_map_attr load_stand_ok map_pt map_probe",
    "pilot.modes.new_nieo_loop": "NewNieoLoop run_home",
    "pilot.modes.wild_travel": "goto_home",
    "pilot.modes.box_items": "read_digits",
    "pilot.modes.dailies": "prep_for",
    "pilot.modes.bag_two": "restore_bag2 reset_bag2 own_team_start take_team",
}.items():
    SOURCES.update({n: (module, n) for n in names.split()})
TRAVEL = {"goto_planet", "goto_other_galaxy", "goto_click", "goto_home"}
SOURCES["WF"] = ("pilot.battle.wild_fight", None)


def __getattr__(name):
    if name not in SOURCES:
        raise AttributeError(name)
    module, attr = SOURCES[name]
    found = importlib.import_module(module)
    if attr is None:
        return found
    return _guarded(getattr(found, attr)) if name in TRAVEL else getattr(found, attr)


def _guarded(f):
    """走路时开着弹框守护。到了地方各模式自己看框，守护就关了。"""
    @functools.wraps(f)
    def go(*args, **kw):
        from pilot.act.dialogs import dialog_guard

        with dialog_guard():
            return f(*args, **kw)
    return go


def run_main(name: str) -> None:
    """命令行入口。-m 启动的那份文件叫 __main__，这里换成正式名字再跑，别的模块引用到的才是同一份。"""
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")      # Windows 默认编码写不了有些字
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
    sys.exit(importlib.import_module(f"pilot.modes.{name}").main())
