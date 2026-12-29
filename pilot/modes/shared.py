"""日常类模式共用函数的入口。这里不实现任何东西，只指向各处唯一的那一份。"""
import importlib

SOURCES = {}
for module, names in {
    "pilot.act.screen": "say save grab click ck wait wait_box_change ui_stable last_map reader game",
    "pilot.act.hands": "hover drag type_text paste_text type_digits",
    "pilot.act.storage": "storage_open close_storage sto_first_page bag2_empty_all",
    "pilot.see.probes": "diff tpl match btn find",
    "pilot.see.battle_view": "in_battle_panel",
    "pilot.see.dialogs": "dlg two_btn two2_btn robot dialog_kind classify victory_open",
    "pilot.act.dialogs": "handle_dialogs clear_dialogs GlobalDialogGuard",
    "pilot.act.walk": "xxabb crazy_click goto_click walk map_arrived map_ready open_world_map goto_planet "
                      "goto_other_galaxy",
    "pilot.act.bag": "bag_open bag_which ensure_bag slot_colors bag_to bag_ok set_first prep_pets heal_page1 "
                     "follow follow_fish bag2_open",
    "pilot.act.login": "a_refresh refresh_to_shield reconnect mode_start nier_restart_due",
    "pilot.act.bonus": "bonus_open bonus_hold",
    "pilot.see.maps": "load_map_attr load_stand_ok map_pt map_probe",
    "pilot.modes.new_nieo_loop": "NewNieoLoop run_home",
    "pilot.modes.wild_travel": "goto_home",
    "pilot.modes.box_items": "read_digits",
    "pilot.modes.dailies": "prep_for",
    "pilot.modes.bag_two": "restore_bag2",
}.items():
    SOURCES.update({n: (module, n) for n in names.split()})
SOURCES["WF"] = ("pilot.battle.wild_fight", None)


def __getattr__(name):
    if name not in SOURCES:
        raise AttributeError(name)
    module, attr = SOURCES[name]
    found = importlib.import_module(module)
    return found if attr is None else getattr(found, attr)
