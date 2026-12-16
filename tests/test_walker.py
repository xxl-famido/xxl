"""와그(10449) 메커니즘 가드 — 【우편】(다른 아군 피격 +1 · 방어 +3, 최대 12) → 필살기 시 우편 수만큼 【소포】(최대 12)
→ 와그를 제외한 아군이 공격하면 팀의 소포 수만큼 그 아군 ATK 10% 발동 후 와그의 소포 제거.
데미지 절대값이 아닌 구조·비율만 본다. 가드 값은 원문(Lv10)에서 손으로 계산했다.

정체성(XXL·나무·전사): 보통 공격 75% + 아군 전체 ATK(자신 기초 ATK 15%, 1턴) + 발동 60%, 필살(CD 3) = 자신 버프
(ATK·발동 스킬 효과·주는 데미지)와 필살기 시 발동 135%(+도장 65%), 아군 전체 발동 스킬 효과 +15%(상시).
해석 기록 mining/autonomy/interpretations/10449.json:
  · 소포 발동 횟수 = 공격한 아군 쪽 팀의 소포 합(= 와그 소포), 그 공격 시점 수                      [data]
  · 소포 발동 피해 = 공격한 아군 ATK·그 아군의 발동 스킬 효과(와그 파5 상시 +15% 포함)·딜은 그 아군 몫   [precedent]
  · 소포 발동 뒤 와그 소포 전부 제거 → 와그 필살 뒤 처음 공격한 다른 아군 한 명이 전부 쓴다 · 와그 자신의 공격은 무관 [data]
  · '공격 시' = 다른 아군의 보통 공격·필살기(추가 행동 포함)                                         [precedent]
  · 다른 아군이 적에게 맞을 때마다 와그 우편 +1(와그 자신 피격은 0)                                   [precedent]
  · 필살기 시 = 필살기 시작 때 우편 수만큼 소포(기존 소포에 더함, 최대 12) → 우편 제거 · 소포는 지속 없음      [data/precedent]
"""
from __future__ import annotations

from woofia_sim.effects import DAMAGE, STACK
from woofia_sim.harness import CharSpec, run_team
from woofia_sim.kit import resolve_kit
from woofia_sim.stats import Investment

WALKER = 10449
CHOI = 10416       # 최유현 — 나무·전사(직접 타격 대조군, 자기 발동 스킬 효과 버프 없음)
LEE = 10423        # 이태호 — 행동 시 행동 +1(턴당 1회) → 한 턴 두 번 공격
IMBUEON = 10410    # 임부언 — 1번 자리 동료 필살 CD −3 + 추가 행동(fed carry)
NAME = "와그"
P1 = "겨울눈 특급 배송"
P4 = "반드시 전한다~☆"
LETTER, PACKAGE = "Letter", "Package"


def _walk(effects):
    for e in effects:
        yield e
        yield from _walk(e.sub_effects)


def _kit(rune: bool = True):
    return resolve_kit(WALKER, Investment(level=60, evo=5), 10, rune)


def _run(team, **kw):
    kw.setdefault("n_dummies", 1)
    kw.setdefault("max_turn", 4)
    kw.setdefault("seed", 0)
    kw.setdefault("never_proc", True)    # 이 동료의 확률은 전부 100% — 결정론
    return run_team(team, **kw)


def _unit(res, name=NAME):
    return next(u for u in res.state.allies if u.name == name)


def _package_hits(res, actor=None, turn=None):
    """다른 아군이 공격 시 낸 소포 발동 피해(와그 파2 10%)."""
    return [ev for ev in res.state.log if ev.detail and ev.detail.get("skillName") == P1
            and ev.detail.get("skillPct") == 10 and ev.actor != NAME
            and (actor is None or ev.actor == actor) and (turn is None or ev.turn == turn)]


# ── 파싱 ────────────────────────────────────────────────────────────────────
def test_all_slots_parse_without_unparsed():
    for rune in (True, False):
        kit = _kit(rune)
        for s in [kit.basic, kit.fatal, *kit.passives]:
            assert not [e for e in _walk(s.effects) if e.kind == "UNPARSED"], (rune, s.slot)


def test_p2_shapes_team_repeat_grantor_remove_and_caps():
    p2 = next(s for s in _kit().passives if s.slot == "passive1")   # 파2(겨울눈 특급 배송)
    grants = [e for e in p2.effects if e.condition == "grant_allies"]
    assert len(grants) == 3 and all("Except self" in g.raw for g in grants)
    on_hit, on_atk_dmg, on_atk_rm = (g.sub_effects[0] for g in grants)
    assert on_hit.condition == "on_attacked"
    assert on_hit.sub_effects[0].kind == STACK and on_hit.sub_effects[0].target == "grantor"
    assert on_hit.sub_effects[0].stack_name == LETTER and on_hit.sub_effects[0].magnitude == 1
    # 팀의 소포 수만큼 = 이벤트 트리거 자체의 반복(공격 발동 피해와 같은 차례)
    assert on_atk_dmg.condition == "on_attack" and on_atk_dmg.repeat_stack == f"team:{PACKAGE}"
    assert [(e.kind, e.magnitude) for e in on_atk_dmg.sub_effects] == [(DAMAGE, 10.0)]
    rm = on_atk_rm.sub_effects[0]
    assert on_atk_rm.condition == "on_attack" and rm.target == "grantor"
    assert rm.stack_name == PACKAGE and rm.magnitude <= -9000
    caps = {e.stack_name: e.max_stacks for e in p2.effects if (e.condition or "").startswith("stack_cap:")}
    assert caps == {LETTER: 12, PACKAGE: 12}
    # 필살기 시: 우편 수만큼 소포 → 우편 제거 → 135% (원문 순서)
    ex = [e for e in p2.effects if e.condition == "on_ex"]
    assert ex[0].sub_effects[0].repeat_stack == f"own:{LETTER}"
    assert ex[0].sub_effects[0].sub_effects[0].stack_name == PACKAGE
    assert ex[1].sub_effects[0].stack_name == LETTER and ex[1].sub_effects[0].magnitude <= -9000
    assert ex[2].sub_effects[0].kind == DAMAGE and ex[2].sub_effects[0].magnitude == 135


# ── 우편 ────────────────────────────────────────────────────────────────────
def test_defend_gives_three_letters_capped_at_twelve():
    """방어마다 우편 +3 — 방어 3번 = 9, 5번 = 12(상한). 적 공격 없음."""
    res = _run([CharSpec(WALKER, position=1, rotation="방방방")], max_turn=3, enemy_hits=-1)
    assert _unit(res).stacks.get(LETTER) == 9
    res = _run([CharSpec(WALKER, position=1, rotation="방")], max_turn=5, enemy_hits=-1)
    assert _unit(res).stacks.get(LETTER) == 12


def test_other_ally_attacked_gives_letter_walker_hit_gives_none():
    """적이 아군 전체를 한 번씩 때린다 → 맞은 다른 아군마다 +1, 와그 자신 피격은 0. 2인 = 턴당 +1, 3인 = +2."""
    solo = _run([CharSpec(WALKER, position=1)], max_turn=2)
    assert _unit(solo).stacks.get(LETTER, 0) == 0
    duo = _run([CharSpec(WALKER, position=1), CharSpec(CHOI, position=2)], max_turn=2)
    assert _unit(duo).stacks.get(LETTER) == 2
    trio = _run([CharSpec(WALKER, position=1), CharSpec(CHOI, position=2), CharSpec(LEE, position=3)], max_turn=2)
    assert _unit(trio).stacks.get(LETTER) == 4


# ── 필살기: 우편 → 소포 ──────────────────────────────────────────────────────
def test_ex_turns_letters_into_packages_then_clears_letters():
    """방어 3번(우편 9) → 4턴 필살: 소포 9, 우편 0. 와그 혼자면 소포를 쓰는 아군이 없어 남는다."""
    res = _run([CharSpec(WALKER, position=1, rotation="방방방궁")], max_turn=4, enemy_hits=-1)
    u = _unit(res)
    assert u.stacks.get(PACKAGE) == 9 and u.stacks.get(LETTER) == 0
    gains = [ev for ev in res.state.log if ev.actor == NAME and ev.turn == 4 and "소포 +1중첩" in ev.text]
    assert len(gains) == 9


def test_walker_own_attacks_neither_use_nor_clear_packages():
    """와그 자신의 보통 공격·다음 필살기는 소포를 쓰지도 지우지도 않는다 — 7턴 필살은 우편 0 이라 그대로 9."""
    res = _run([CharSpec(WALKER, position=1, rotation="방방방궁")], max_turn=7, enemy_hits=-1)
    assert _unit(res).stacks.get(PACKAGE) == 9
    assert not _package_hits(res)


# ── 소포: 다른 아군 공격 시 ──────────────────────────────────────────────────
def test_first_attacking_ally_uses_all_packages_then_cleared():
    """3인(와그 1번): 1~3턴 다른 아군 2명 피격 = 우편 6 → 4턴 필살 소포 6 → 바로 뒤 최유현 공격이 6회, 이태호는 0."""
    res = _run([CharSpec(WALKER, position=1), CharSpec(CHOI, position=2), CharSpec(LEE, position=3)], max_turn=4)
    assert len(_package_hits(res, actor="최유현", turn=4)) == 6
    assert not _package_hits(res, actor="오봉산군 이태호")
    assert sorted({ev.turn for ev in _package_hits(res)}) == [4]
    assert _unit(res).stacks.get(PACKAGE) == 0


def test_package_hit_uses_attacker_atk_and_its_trigger_effect():
    """소포 피해 = 공격한 아군 ATK 10% · 발동 판정 · 발동 스킬 효과는 그 아군 것(와그 파5 상시 +15%)뿐 —
    와그 필살의 '자신 발동 스킬 효과 +30%' 는 들어가지 않는다. 딜은 공격한 아군 몫."""
    res = _run([CharSpec(WALKER, position=1), CharSpec(CHOI, position=2)], max_turn=4)
    hits = _package_hits(res, actor="최유현")
    assert hits
    choi_hit = next(ev for ev in res.state.log if ev.actor == "최유현" and ev.turn == 4 and ev.detail
                    and ev.detail.get("act") == "필살")
    for ev in hits:
        d = ev.detail
        assert d["act"] == "발동"
        assert d["atkTotal"] == choi_hit.detail["atkTotal"]
        assert [(c["by"], c["v"]) for c in d["eff"]] == [(WALKER, 15.0)]
        assert abs(ev.amount - d["atkTotal"] * 0.10 * 1.15) < 1.0
    walker_ex_proc = next(ev for ev in res.state.log if ev.actor == NAME and ev.turn == 4 and ev.detail
                          and ev.detail.get("skillPct") == 135)
    assert sum(c["v"] for c in walker_ex_proc.detail["eff"]) == 45.0     # 와그 자신 = 15 + 필살 30
    total_choi = res.per_char_damage["최유현"]
    assert total_choi >= sum(ev.amount for ev in hits) > 0


def test_ally_acting_before_walker_uses_packages_next_turn():
    """행동 순서: 와그보다 먼저 행동하는 아군은 필살 턴엔 소포가 없고 다음 턴 첫 공격에서 쓴다."""
    team = [CharSpec(CHOI, position=1, priority=0), CharSpec(WALKER, position=2, priority=5)]
    res = _run(team, max_turn=5)
    assert {ev.turn for ev in _package_hits(res, actor="최유현")} == {5}
    assert len(_package_hits(res, actor="최유현", turn=5)) == 3      # 1~3턴 최유현 피격 3 → 4턴 필살 소포 3


# ── 동료 상호작용 ────────────────────────────────────────────────────────────
def test_lee_two_actions_only_first_attack_uses_packages():
    """이태호(턴당 행동 2회)가 와그 바로 뒤: 첫 공격이 소포 전부를 쓰고 같은 턴 두 번째 공격은 0."""
    res = _run([CharSpec(WALKER, position=1), CharSpec(LEE, position=2)], max_turn=4)
    hits = _package_hits(res, actor="오봉산군 이태호", turn=4)
    assert len(hits) == 3
    assert len({ev.action_id for ev in hits}) == 1
    lee_actions_t4 = {ev.action_id for ev in res.state.log if ev.actor == "오봉산군 이태호" and ev.turn == 4
                      and ev.detail and ev.detail.get("act") in ("평타", "필살")}
    assert len(lee_actions_t4) == 2


def test_imbueon_bonus_ex_adds_no_packages_and_keeps_existing():
    """교차 점검: 1번 자리 와그가 임부언 필살로 같은 턴 두 번째 필살 — 첫 필살이 우편을 지워 소포 추가 0, 기존 소포 유지."""
    res = _run([CharSpec(WALKER, position=1), CharSpec(IMBUEON, position=2)], max_turn=4)
    ex_turns = [ev.turn for ev in res.state.log if ev.actor == NAME and ev.detail and ev.detail.get("skillPct") == 135]
    t = next(t for t in ex_turns if ex_turns.count(t) == 2)
    gains = [ev for ev in res.state.log if ev.actor == NAME and ev.turn == t and "소포 +1중첩" in ev.text]
    first_ex, second_ex = [ev.action_id for ev in res.state.log if ev.actor == NAME and ev.turn == t
                           and ev.detail and ev.detail.get("skillPct") == 135]
    assert gains and all(ev.action_id == first_ex for ev in gains)
    assert second_ex != first_ex
