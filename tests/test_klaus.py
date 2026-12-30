"""북경 특사 클라우스(10450) 메커니즘 가드 — 적의 【나쁜 아이 명단】·아군의 【착한 아이 도장】을 모아 필살기 때 중첩 수만큼
적 받는 데미지·아군 주는 데미지 +2%(각각 최대 15중첩, 2턴)로 바꾸고, 【선물 룰렛】 중첩 수(정확히 1·2·3·4)에 따라 다른 아군 버프를 준다.
데미지 절대값이 아닌 구조·중첩 수만 본다. 가드 값은 원문(Lv10)에서 손으로 계산했다.

정체성(XXL·빛·보조): 직접 피해 없는 보통 공격·필살기(CD 3), 2턴마다 랜덤 적 80% + 인접 동료 ATK +20%.
해석 기록 mining/autonomy/interpretations/10450.json.
"""
from __future__ import annotations

import pytest

from woofia_sim.effects import BUFF, DAMAGE, DEBUFF, STACK, parse_line
from woofia_sim.engine import _gate_ok
from woofia_sim.harness import CharSpec, run_team
from woofia_sim.kit import resolve_kit
from woofia_sim.stats import Investment

KLAUS = 10450
CHOI = 10416       # 최유현 — 턴당 행동 1회
LEE = 10423        # 이태호 — 행동 시 행동 +1(턴당 1회) → 한 턴 두 번 공격
JETBLACK = 10418   # 제트블랙 — 자리 채우기
IMBUEON = 10410    # 임부언 — 1번 자리 동료 필살 CD −3 + 추가 행동
PORBEAR = 10422    # 포르베어 — 파5 '상어 수탄 = 3중첩'
NAME = "북경 특사 클라우스"
P5 = "★겨울 눈의 기적★"
NAUGHTY, STAMP, ROULETTE = "Naughty List", "Good Kid Stamp", "Gift Roulette"
ROULETTE_STATS = {1: ("basic_eff_pct", 70.0), 2: ("trigger_eff_pct", 45.0), 3: ("ex_eff_pct", 50.0), 4: ("atk_pct", 35.0)}


def _walk(effects):
    for e in effects:
        yield e
        yield from _walk(e.sub_effects)


def _kit(rune: bool = True, level: int = 10):
    return resolve_kit(KLAUS, Investment(level=60, evo=5), level, rune)


def _run(team, **kw):
    kw.setdefault("n_dummies", 1)
    kw.setdefault("max_turn", 4)
    kw.setdefault("seed", 0)
    kw.setdefault("never_proc", True)
    kw.setdefault("enemy_hits", -1)      # 기본 = 적 공격 없음(중첩 수를 손으로 센다)
    return run_team(team, **kw)


def _unit(res, name=NAME):
    return next(u for u in res.state.allies if u.name == name)


def _from_klaus(unit, stat):
    """클라우스 패시브가 그 유닛에 건 버프·디버프 값들."""
    return [b.value for b in unit.buffs if b.owner == KLAUS and b.stat == stat]


# ── 파싱 ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("rune", [True, False])
@pytest.mark.parametrize("level", [1, 5, 10])
def test_all_slots_parse(rune, level):
    kit = _kit(rune, level)
    effs = [e for s in [kit.basic, kit.fatal, *kit.passives] for e in _walk(s.effects)]
    assert effs and not [e for e in effs if e.kind == "UNPARSED" or (e.target or "").startswith("raw:")]


def test_shapes_follow_the_skill_text():
    kit = _kit()
    p2 = next(s for s in kit.passives if s.slot == "passive1")
    rep = {e.repeat_stack: e.sub_effects[0] for e in p2.effects if e.repeat_stack}
    assert set(rep) == {NAUGHTY, f"team:{STAMP}"}
    assert (rep[NAUGHTY].kind, rep[NAUGHTY].target, rep[NAUGHTY].stat) == (DEBUFF, "all_enemies", "dmg_taken_pct")
    assert (rep[f"team:{STAMP}"].kind, rep[f"team:{STAMP}"].target, rep[f"team:{STAMP}"].stat) == (BUFF, "allies", "dmg_dealt_pct")
    assert all((e.magnitude, e.duration, e.max_stacks) == (2.0, 2, 15) for e in rep.values())
    p3 = next(s for s in kit.passives if s.slot == "passive2")
    gates = {e.max_stacks: e for e in p3.effects if e.condition == "on_ex"}
    assert {n: (g.sub_effects[0].stat, g.sub_effects[0].magnitude) for n, g in gates.items()} == ROULETTE_STATS
    assert all(g.gate_eq for g in gates.values())


def test_stack_caps_are_fifteen_on_every_grant_line():
    """두 스택을 주는 모든 줄의 상한 = 15(도장 패시브 4·2중첩 줄, 파5 1중첩 줄 포함) — 해석 10450-P1-stamp-cap."""
    grants = [e for s in _kit().passives for e in _walk(s.effects)
              if e.kind == STACK and e.magnitude > 0 and e.stack_name in (NAUGHTY, STAMP)]
    assert len(grants) == 7 and {e.max_stacks for e in grants} == {15}


# ── 명단·도장 → 필살기 ───────────────────────────────────────────────────────
def test_ex_turns_counted_stacks_into_two_percent_each_then_clears():
    """클라우스+최유현, 4턴 필살. 명단 = 도장 패시브 4 + 보통 공격 3 + 파5(2·4턴) 2 = 9 → 받는 데미지 +18%.
    도장 = 2 + 최유현 공격 3 + 파5 2 = 7 → 아군 전체(클라우스 포함) 주는 데미지 +14%. 그 뒤 양쪽 중첩 0,
    같은 턴 최유현의 공격은 명단이 없는 적을 때리므로 도장을 얻지 못한다."""
    before = _run([CharSpec(KLAUS, position=1), CharSpec(CHOI, position=2)], max_turn=3)
    assert before.state.enemies[0].stacks[NAUGHTY] == 8 and _unit(before, "최유현").stacks[STAMP] == 6
    res = _run([CharSpec(KLAUS, position=1), CharSpec(CHOI, position=2)])
    foe, choi = res.state.enemies[0], _unit(res, "최유현")
    assert _from_klaus(foe, "dmg_taken_pct") == [2.0] * 9
    assert _from_klaus(choi, "dmg_dealt_pct") == [2.0] * 7 == _from_klaus(_unit(res), "dmg_dealt_pct")
    assert foe.stacks[NAUGHTY] == 0 and choi.stacks[STAMP] == 0


def test_enemy_total_counts_all_enemies_and_caps_at_fifteen():
    """적 2명: 4×2 + 3 + 2 = 13, 적 3명: 4×3 + 3 + 2 = 17 → 효과는 15중첩까지. 적마다 같은 값이 걸린다."""
    for n, want in ((2, 13), (3, 15)):
        res = _run([CharSpec(KLAUS, position=1)], n_dummies=n)
        assert [len(_from_klaus(f, "dmg_taken_pct")) for f in res.state.enemies] == [want] * n


def test_every_ally_hit_including_klaus_adds_naughty_to_the_attacker():
    """1턴: 도장 패시브 4 + 보통 공격 1 + 피격(맞은 아군마다 +1, 클라우스 자신 포함)."""
    solo = _run([CharSpec(KLAUS, position=1)], max_turn=1, enemy_hits=0)
    duo = _run([CharSpec(KLAUS, position=1), CharSpec(CHOI, position=2)], max_turn=1, enemy_hits=0)
    assert solo.state.enemies[0].stacks[NAUGHTY] == 6
    assert duo.state.enemies[0].stacks[NAUGHTY] == 7


def test_stamp_needs_naughty_on_the_target_before_the_attack():
    """도장 OFF(시작 중첩 없음)·최유현이 먼저 행동: 1턴 공격은 명단이 없어 0, 2턴부터 +1(파5 인접 +1 은 2턴에 함께)."""
    team = [CharSpec(CHOI, position=1, priority=0), CharSpec(KLAUS, position=2, rune=False, priority=5)]
    assert _unit(_run(team, max_turn=1), "최유현").stacks.get(STAMP, 0) == 0
    assert _unit(_run(team, max_turn=2), "최유현").stacks.get(STAMP, 0) == 2


def test_stacks_grow_past_the_first_grant_up_to_fifteen():
    """필살기를 쓰지 않으면 명단·도장이 15까지 쌓이고 멈춘다. 클라우스 자신은 도장을 얻지 않는다."""
    team = [CharSpec(KLAUS, position=1, rotation="평"), CharSpec(CHOI, position=2)]
    res = _run(team, max_turn=16)
    assert res.state.enemies[0].stacks[NAUGHTY] == 15 and _unit(res, "최유현").stacks[STAMP] == 15
    assert _unit(res).stacks.get(STAMP, 0) == 0


# ── 선물 룰렛 ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("rune, choi_plan, want", [
    (False, "방방방", 0), (False, "방방평", 1), (False, "방평평", 2), (False, "평평평", 3),
    (True, "평평평", 4), (True, "평평방", 3),
])
def test_roulette_gives_only_the_buff_of_the_exact_count(rune, choi_plan, want):
    """다른 아군 공격 +1 · 방어 −1(0~4). 4턴 필살 때 그 중첩 수의 버프 하나만 — 3중첩이면 1·2중첩 버프는 없다."""
    team = [CharSpec(KLAUS, position=1, rune=rune), CharSpec(CHOI, position=2, rotation=choi_plan + "평")]
    assert _unit(_run(team, max_turn=3)).stacks.get(ROULETTE, 0) == want
    choi = _unit(_run(team), "최유현")
    ex_buffs = {(b.stat, b.value) for b in choi.buffs if b.owner == KLAUS and b.src_skill == "선물 보너스"}
    assert ex_buffs == ({ROULETTE_STATS[want]} if want else set())


def test_klaus_own_actions_do_not_move_the_roulette():
    for plan in ("평", "방"):
        res = _run([CharSpec(KLAUS, position=1, rotation=plan)], max_turn=3)
        assert _unit(res).stacks[ROULETTE] == 2      # 도장 패시브 2 그대로


# ── 파5 ─────────────────────────────────────────────────────────────────────
def test_every_two_turns_only_adjacent_allies_get_atk_and_stamp():
    """4인 링에서 1번 클라우스의 인접 = 2·4번. 2턴 시작에 ATK +20%·도장 +1, 3번·클라우스는 없음."""
    team = [CharSpec(KLAUS, position=1), CharSpec(CHOI, position=2, rotation="방"),
            CharSpec(LEE, position=3, rotation="방"), CharSpec(JETBLACK, position=4, rotation="방")]
    res = _run(team, max_turn=2)
    got = {u.slot + 1: (20.0 in _from_klaus(u, "atk_pct"), u.stacks.get(STAMP, 0)) for u in res.state.allies}
    assert got == {1: (False, 0), 2: (True, 3), 3: (False, 2), 4: (True, 3)}


def test_random_hit_and_naughty_land_on_the_same_enemy():
    """적 3명: 파5 피해를 입은 바로 그 적이 명단 +1 을 얻고, 시드에 따라 맞는 적이 달라진다."""
    struck = set()
    for seed in range(12):
        res = _run([CharSpec(KLAUS, position=1, rotation="방")], n_dummies=3, max_turn=2, seed=seed)
        hits = [ev for ev in res.state.log if ev.detail and ev.detail.get("skillName") == P5]
        assert [ev.detail["act"] for ev in hits] == ["발동"] and hits[0].turn == 2
        extra = [f.name for f in res.state.enemies if f.stacks[NAUGHTY] == 5]
        assert len(extra) == 1 and f"→ {extra[0]} " in hits[0].text
        struck.add(extra[0])
    assert len(struck) > 1


# ── 동료 상호작용 ────────────────────────────────────────────────────────────
def test_lee_two_attacks_give_two_stamps_and_two_roulette():
    """도장 OFF, 클라우스가 먼저 명단을 붙인 1턴: 이태호 공격 2번 = 도장 2·룰렛 2."""
    res = _run([CharSpec(KLAUS, position=1, rune=False), CharSpec(LEE, position=2)], max_turn=1)
    assert _unit(res, "오봉산군 이태호").stacks[STAMP] == 2 and _unit(res).stacks[ROULETTE] == 2


def test_imbueon_second_ex_same_turn_counts_only_new_stacks():
    """1번 클라우스가 임부언 필살로 같은 턴 필살 2회: 첫 필살이 중첩을 지웠으므로 두 번째는 명단·도장 버프를 더하지 않고,
    첫 필살의 버프는 그대로 남는다."""
    res = _run([CharSpec(KLAUS, position=1), CharSpec(IMBUEON, position=2)])
    ex = [ev.action_id for ev in res.state.log if ev.actor == NAME and ev.turn == 4 and "필살 디버프" in ev.text]
    assert len(ex) == 2
    marks = [ev.action_id for ev in res.state.log if ev.actor == NAME and ev.turn == 4 and "받는딜 +2%" in ev.text]
    assert len(marks) == 9 and set(marks) == {ex[0]}
    assert len(_from_klaus(res.state.enemies[0], "dmg_taken_pct")) == 9


# ── 일반 규칙: 이벤트 게이트의 '= N' ───────────────────────────────────────────
def test_equals_gate_is_exact_and_at_least_gate_is_not():
    """'= N' 은 정확히 N, '≧ N' 은 N 이상. 포르베어 파5(상어 수탄 = 3중첩)도 4중첩에서는 발동하지 않는다."""
    eq = parse_line("When own Water Bullet = 3 stack(s), on Basic Attack, trigger: Own ATK +10% for 1 turn(s).")
    ge = parse_line("When own Water Bullet ≧ 3 stack(s), on Basic Attack, trigger: Own ATK +10% for 1 turn(s).")
    assert eq.gate_eq and not ge.gate_eq
    res = _run([CharSpec(PORBEAR, position=1)], max_turn=1)
    u = res.state.allies[0]
    sub = next(s for s in u.subs if s.gate_eq)
    for held, want in ((2, False), (3, True), (4, False)):
        u.stacks["Water Bullet"] = held
        assert _gate_ok(u, sub.gate_stack, sub.gate_count, sub.gate_eq) is want
        assert _gate_ok(u, sub.gate_stack, sub.gate_count) is (held >= 3)


def test_klaus_deals_only_the_passive_hit():
    """보통 공격·필살기에는 피해가 없다 — 클라우스의 피해는 파5(발동)뿐."""
    res = _run([CharSpec(KLAUS, position=1)], max_turn=8)
    assert {(ev.detail["skillName"], ev.detail["skillPct"]) for ev in res.state.log
            if ev.actor == NAME and ev.amount > 0} == {(P5, 80.0)}
    assert not [e for s in (_kit().basic, _kit().fatal) for e in _walk(s.effects) if e.kind == DAMAGE]
