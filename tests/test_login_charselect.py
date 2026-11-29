from jx3auto.features.login.charselect import character_template


def test_template_name_uses_character_name():
    assert character_template({"character": "示例角色"}, "示例角色") == "login/characters/示例角色"


def test_template_name_sanitizes_illegal_chars():
    assert character_template({}, 'a/b:c*d') == "login/characters/a_b_c_d"


def test_template_name_falls_back_to_config_character():
    assert character_template({"character": "吕清玄@隐客"}, None) == "login/characters/吕清玄@隐客"
