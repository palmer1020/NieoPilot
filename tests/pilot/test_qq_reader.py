from pilot.modes import qq_reader as Q


def row(text, y=0):
    return {"text": text, "x": 0, "y": y, "w": 10, "h": 10}


def test_codes_from_notice():
    en = [row("12.17 ABCDEFGHJKMNPQR", 60), row("NIEOCODElABCDEFG", 20), row("hello", 40), row("12.18", 50)]
    assert Q.codes_from_notice(en, []) == ["NIEOCODEIABCDEFG", "ABCDEFGHJKMNPQR"]


def test_code_with_leading_space():
    assert Q.codes_from_notice([row("ABCDEFGHJKMNPQR", 60)], [row("前 面 有 空 格", 62)]) == [" ABCDEFGHJKMNPQR"]


def test_codes_from_chat():
    assert Q.codes_from_chat([row("新码 ABCDEFGHJKMNPQRS"), row("ABC"), row("ABCDEFGHJKMNPQRSTUVW")]) == ["ABCDEFGHJKMNPQRS"]


def test_new_lines():
    assert Q.new_lines(["a", "b"], []) == []
    assert Q.new_lines(["b", "c", "d"], ["a", "b"]) == ["c", "d"]
    assert Q.new_lines(["a", "b"], ["a", "b"]) == []


def test_no_group_name_does_nothing(monkeypatch):
    monkeypatch.setattr(Q, "load_local", dict)
    assert not Q.scan_notice()
