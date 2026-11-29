from jx3auto.features.login.decide import Budgets, Observation, decide


def obs(**kw):
    base = dict(
        launcher_visible=False,
        start_button=False,
        updating=False,
        login_form=False,
        char_select=False,
        hud=False,
        error=None,
        queue_elapsed_s=0.0,
    )
    base.update(kw)
    return Observation(**base)


def test_hud_means_done_first():
    assert decide(obs(hud=True, login_form=True), Budgets()).action == "done"


def test_error_stops_immediately():
    d = decide(obs(error="already_online", hud=False), Budgets())
    assert d.action == "stop" and "already_online" in d.reason


def test_no_launcher_visible_launches_it():
    assert decide(obs(), Budgets()).action == "launch_launcher"


def test_launcher_visible_without_start_button_waits_for_update():
    assert decide(obs(launcher_visible=True, updating=True), Budgets()).action == "wait_update"


def test_launcher_ready_clicks_start():
    assert decide(obs(launcher_visible=True, start_button=True), Budgets()).action == "click_start"


def test_login_form_fills_credentials():
    assert decide(obs(login_form=True), Budgets()).action == "fill_form"


def test_character_select_picks_character():
    assert decide(obs(char_select=True), Budgets()).action == "pick_character"


def test_queue_over_budget_asks_human():
    d = decide(obs(queue_elapsed_s=121.0), Budgets(queue_s=120.0))
    assert d.action == "queue_wait"


def test_coordinates_visible_means_done():
    """读到坐标就算进世界：2026-11-29 实测 HUD 图标没匹配上，流程在
    「客户端正在加载」里死循环了 10 分钟（内存涨到 477MB）。"""
    assert decide(obs(in_world=True), Budgets()).action == "done"


def test_in_world_beats_loading_wait():
    """客户端在跑、HUD 没命中，但能读到坐标 → 必须判 done 而不是继续等。"""
    d = decide(obs(client_running=True, hud=False, in_world=True), Budgets())
    assert d.action == "done"
    assert "坐标" in d.reason

def test_still_loading_without_coordinates_keeps_waiting():
    d = decide(obs(client_running=True, hud=False, in_world=False), Budgets())
    assert d.action == "wait_loading"
