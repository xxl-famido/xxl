"""말폰(10447) 메커니즘 가드 — 지속 데미지 지원(주는/받는 지속 데미지) · 피사체 선정/초점 맞추기 → 필살기 시 중첩 수만큼
아군 주는 데미지·ATK · 도장 3중첩 공격 시 적 전체 지속 데미지 두 줄 · 아군 전체 '중독 대상 적중 시 30%'.
데미지 절대값이 아닌 구조·비율만 본다. 가드 값은 원문(Lv10)에서 손으로 계산했다.

정체성(XXL·나무·보조): 보통 공격 = 아군 전체 주는 지속 데미지 +8%(3턴·최대 2중첩), 필살(CD 3) = 아군 전체 주는 지속 데미지 +16%(2턴)
+ 아군 전체 ATK(자신 기초 ATK 24%, 1턴). 보통 공격·필살기 모두 피해가 없다.
해석 기록 mining/autonomy/interpretations/10447.json:
  · 주는 지속 데미지 = 모이루와 같은 시전자측 채널, DoT 부여 시점 값 · 보통 공격 2중첩 + 필살 줄은 따로 합산            [data/precedent]
  · 받는 지속 데미지 +10% = 3·6·9턴 시작, 적 전체, 영구, 최대 3중첩, 지속 데미지 틱에만                                [data/precedent]
  · 필살기 시 '중첩 수만큼' = 필살기 시작 때 수(같은 필살기의 '제거' 보다 먼저) · 1턴 버프는 같은 필살기 발동 피해 뒤      [precedent]
  · 도장 '≧3 공격 시' = 행동 시작 때 중첩으로 판정, 피해 없는 보통 공격·필살기도 '공격' · 두 줄 = 지속 데미지 2개 공존    [precedent]
  · 파5 = 아군 각자의 공격 본문이 목표물에 피해를 줬고 그 목표물이 공격 시작 때 지속 데미지 보유 → 그 아군 ATK 30% 발동   [precedent/assumed]
"""
from __future__ import annotations

from woofia_sim.effects import BUFF, DAMAGE, DEBUFF, STAT_ATK, STAT_DMG_DEALT, STAT_DOT_DEALT, STAT_DOT_TAKEN, TRIGGER
from woofia_sim.harness import CharSpec, run_team
from woofia_sim.kit import resolve_kit
from woofia_sim.stats import Investment

MAL = 10447
MOIRU = 10436      # 모이루 — 나무·방해, 보통 공격 시 지속 데미지(50%·3턴)
CHOI = 10416       # 최유현 — 나무·전사, 지속 데미지 없음(직접 타격 대조군)
IMBUEON = 10410    # 임부언 — 1번 자리 동료 필살 CD −3 + 추가 행동(fed carry)
CODE_XY = 10446    # 코드XY — 영문 스택명 'Focus'(비축)가 말폰 '초점 맞추기'와 같다
NAME = "말폰"
P1 = "마음속 그 풍경"
P2 = "찰나의 풍경"
P4 = "파노라마 노출"
ULT = "셔터를 누르다"


def _walk(effects):
    for e in effects:
        yield e
        yield from _walk(e.sub_effects)


def _kit(rune: bool = True):
    return resolve_kit(MAL, Investment(level=60, evo=5), 10, rune)


def _run(team, **kw):
    kw.setdefault("n_dummies", 1)
    kw.setdefault("max_turn", 4)
    kw.setdefault("seed", 0)
    kw.setdefault("never_proc", True)    # 이 동료의 확률은 전부 100% — 결정론
    return run_team(team, **kw)


def _team(*ids, rune=True):
    return [CharSpec(c, position=i + 1, rune=rune) for i, c in enumerate(ids)]


def _unit(res, name=NAME):
    return next(u for u in res.state.allies if u.name == name)


def _dummy(res):
    return res.state.enemies[0]


def _dot_ticks(res, actor=NAME, turn=None):
    return [ev for ev in res.state.log if ev.detail and ev.detail.get("effLabel") == "지속딜"
            and ev.actor == actor and (turn is None or ev.turn == turn)]


def _dot_applies(res, actor=NAME):
    return [ev.turn for ev in res.state.log if ev.actor == actor and "지속딜 →" in ev.text and "%/턴" in ev.text]


def _p4_hits(res, actor):
    return [ev for ev in res.state.log if ev.detail and ev.detail.get("skillName") == P4
            and ev.actor == actor and ev.detail.get("skillPct") is not None]


def _by(comps, owner=MAL, skill=None):
    return sum(c["v"] for c in comps if c.get("by") == owner and (skill is None or c.get("skill") == skill))


# ── 파싱 ────────────────────────────────────────────────────────────────────
def test_no_unparsed_lines_rune_on_and_off():
    for rune in (True, False):
        k = _kit(rune)
        for sl in [k.basic, k.fatal, *k.passives]:
            assert not [e.raw for e in _walk(sl.effects) if e.kind == "UNPARSED"], (rune, sl.slot)


def test_slots_parse_to_dot_support_shapes():
    k = _kit(True)
    (ba,) = k.basic.effects
    assert (ba.kind, ba.target, ba.stat, ba.magnitude, ba.duration, ba.max_stacks) == \
        (BUFF, "allies", STAT_DOT_DEALT, 8.0, 3, 2)
    ult_dot, ult_atk = k.fatal.effects
    assert (ult_dot.target, ult_dot.stat, ult_dot.magnitude, ult_dot.duration) == ("allies", STAT_DOT_DEALT, 16.0, 2)
    assert ult_atk.of_base_atk and ult_atk.magnitude == 24.0 and ult_atk.duration == 1
    p2 = next(sl for sl in k.passives if sl.slot == "passive2")
    (deb,) = [e for e in _walk(p2.effects) if e.kind == DEBUFF]
    assert (deb.target, deb.stat, deb.magnitude, deb.duration, deb.max_stacks) == \
        ("all_enemies", STAT_DOT_TAKEN, 10.0, -1, 3)
    sig = [e for sl in k.passives for e in sl.effects if e.kind == TRIGGER and e.stack_name in ("Framing", "Focus")
           and e.condition == "on_attack"]
    assert sorted((e.stack_name, e.max_stacks) for e in sig) == [("Focus", 3), ("Framing", 3)]
    for e in sig:
        (dot,) = e.sub_effects
        assert (dot.kind, dot.target, dot.magnitude, dot.duration, dot.each_turn) == (DAMAGE, "all_enemies", 18.0, 3, True)
    p4 = next(sl for sl in k.passives if sl.slot == "passive4")
    (grant,) = p4.effects
    (inner,) = grant.sub_effects
    assert grant.condition == "grant_allies"
    assert (inner.condition, inner.target_stack, inner.need_hit) == ("on_attack", "Poisoned", True)
    assert inner.sub_effects[0].magnitude == 30.0 and inner.sub_effects[0].kind == DAMAGE


# ── 주는/받는 지속 데미지 ──────────────────────────────────────────────────────
def test_dot_dealt_basic_two_stacks_plus_ex_line_feed_dot_snapshot():
    """T3 보통 공격 도장 DoT = 보통 공격 2중첩(8+8). T4 필살 DoT = 보통 공격 2중첩 + 필살 16 = 32(따로 합산).
    받는 지속 데미지는 3턴 시작 1중첩(10) — 틱 시점 대상측."""
    res = _run(_team(MAL))
    t3, t4 = _dot_ticks(res, turn=3), _dot_ticks(res, turn=4)
    assert len(t3) == 2 and len(t4) == 2                       # 두 줄 = 지속 데미지 2개
    assert _by(t3[0].detail["dotDealt"]) == 16
    assert _by(t4[0].detail["dotDealt"]) == 32
    assert _by(t4[0].detail["dotTaken"], skill=P2) == 10


def test_dot_taken_every_three_turns_permanent_and_dot_only():
    res = _run(_team(MAL, CHOI, rune=False), max_turn=10)
    taken = [b for b in _dummy(res).buffs if b.stat == STAT_DOT_TAKEN and b.owner == MAL]
    assert [b.value for b in taken] == [10.0, 10.0, 10.0] and all(b.turns == -1 for b in taken)
    turns = [ev.turn for ev in res.state.log if ev.actor == NAME and "받는 지속딜" in ev.text]
    assert turns == [3, 6, 9]
    # 직접 타격(최유현 보통 공격·필살기)에는 받는 지속 데미지가 붙지 않는다
    hits = [ev for ev in res.state.log if ev.actor == "최유현" and ev.detail and ev.detail.get("skillPct") is not None
            and ev.turn >= 9]
    assert hits and all(not ev.detail["dotTaken"] for ev in hits)


# ── 피사체 선정 · 초점 맞추기 → 필살기 ─────────────────────────────────────────
def test_ex_counts_stacks_before_removal_and_buffs_allies_one_turn():
    """기본 계획: 보통 공격 T1·T2 + 3턴 시작 + T3 보통 공격 → T4 필살기 시작 때 3중첩(상한) → 주는 데미지 +5%×3,
    ATK +11.25%×3, 그 뒤 두 스택 제거."""
    res = _run(_team(MAL, CHOI, rune=False), max_turn=5)
    mal = _unit(res)
    assert mal.stacks.get("Framing", 0) == 1 and mal.stacks.get("Focus", 0) == 1     # T4 제거 뒤 T5 보통 공격 1
    ex_hits = [ev for ev in res.state.log if ev.actor == "최유현" and ev.turn == 4 and ev.detail
               and ev.detail.get("skillPct") is not None]
    assert ex_hits
    d = ex_hits[0].detail
    assert _by(d["dealt"], skill=P1) == 15
    assert abs(_by(d["atk"], skill=P1) - 33.75) < 1e-9
    # 1턴: 다음 턴(T5) 최유현 타격에는 없다
    t5 = [ev for ev in res.state.log if ev.actor == "최유현" and ev.turn == 5 and ev.detail
          and ev.detail.get("skillPct") is not None]
    assert t5 and _by(t5[0].detail["dealt"], skill=P1) == 0


# ── 도장 패시브: 3중첩 공격 시 적 전체 지속 데미지 ─────────────────────────────
def test_rune_dot_turns_follow_action_start_gate():
    """3턴: 시작 때 3턴마다 +1 → 보통 공격 시작 때 3중첩 → 발동. 6·9턴: 시작 2중첩(보통 공격이 3을 만들지만 같은 행동은
    판정 밖). 필살 4·7·10턴: 시작 3중첩 → 발동(제거보다 먼저). 줄마다 1개씩."""
    res = _run(_team(MAL), max_turn=10)
    assert _dot_applies(res) == [3, 3, 4, 4, 7, 7, 10, 10]
    assert _dot_applies(_run(_team(MAL, rune=False), max_turn=10)) == []


def test_two_rune_lines_are_two_coexisting_dots_refreshed_per_line():
    res = _run(_team(MAL), max_turn=4)
    mal = _unit(res)
    assert len([d for d in mal.dots if d[0] is _dummy(res)]) == 2        # T3 두 개를 T4 가 줄마다 갱신(4개 아님)
    assert all(d[2] == 3 - 1 for d in mal.dots)                          # T4 재부여 3턴 − T4 틱 1


# ── 파5: 중독 대상 적중 시 30% ────────────────────────────────────────────────
def test_p4_needs_a_real_hit_and_a_poisoned_target():
    """적중 필요(precedent) · 공격 1회에 목표물 1명 1번 [assumed: 10447-P4-once-per-attack]."""
    # 말폰 자신의 보통 공격·필살기는 피해가 없어 적중 대상이 없다 → 자기 파5는 발동하지 않는다
    solo = _run(_team(MAL), max_turn=10)
    assert _dot_applies(solo) and not _p4_hits(solo, NAME)
    # 지속 데미지가 없으면(도장 OFF·DoT 동료 없음) 발동하지 않는다
    assert not _p4_hits(_run(_team(MAL, CHOI, rune=False), max_turn=6), "최유현")
    # 도장 ON: 말폰(보조라 먼저 행동)이 3턴 보통 공격에 DoT → 같은 턴 최유현 공격부터 공격마다 1회
    res = _run(_team(MAL, CHOI), max_turn=6)
    hits = _p4_hits(res, "최유현")
    assert sorted({ev.turn for ev in hits}) == [3, 4, 5, 6]
    assert len(hits) == 4 and all(ev.detail["skillPct"] == 30 and ev.detail["act"] == "발동" for ev in hits)


def test_p4_poison_judged_at_attack_start_with_moiru():
    """모이루 1턴 보통 공격이 처음 DoT 를 건다 → 그 공격은 시작 때 중독이 없어 파5 미발동, 2턴부터 발동(공적 = 모이루)."""
    res = _run(_team(MAL, MOIRU, rune=False), max_turn=3)
    turns = [ev.turn for ev in _p4_hits(res, "모이루")]
    assert turns and 1 not in turns and turns[0] == 2


def test_moiru_dot_tick_carries_malphon_dot_dealt():
    """시너지: 모이루 지속 데미지 틱에 말폰 주는 지속 데미지가 붙는다(부여 시점 값). T1 = 보통 공격 8."""
    res = _run(_team(MAL, MOIRU, rune=False), max_turn=4)
    t1 = _dot_ticks(res, actor="모이루", turn=1)
    assert t1 and _by(t1[0].detail["dotDealt"]) == 8
    t4 = _dot_ticks(res, actor="모이루", turn=4)
    assert t4 and _by(t4[0].detail["dotDealt"]) == 32


def test_imbueon_bonus_ex_finds_no_stacks_and_refreshes_same_lines():
    """교차 점검: 1번 자리 말폰이 임부언 필살로 같은 턴 두 번째 필살 — 첫 필살이 지운 뒤라 중첩 버프·도장 DoT 없음,
    본문 같은 줄(고정 ATK·주는 지속 데미지)은 갱신(2배가 아님)."""
    res = _run([CharSpec(MAL, position=1), CharSpec(IMBUEON, position=2)], max_turn=4)
    t4 = [ev.text for ev in res.state.log if ev.actor == NAME and ev.turn == 4]
    assert sum("고정ATK" in t for t in t4) == 2                       # 필살 두 번
    assert sum("주는딜 +5%" in t for t in t4) == 3                    # 첫 필살만 3중첩
    assert _dot_applies(res).count(4) == 2                             # 도장 DoT 도 첫 필살만(두 줄)
    for u in res.state.allies:
        flat = [b for b in u.buffs if b.owner == MAL and b.stat == "atk_flat"]
        assert len(flat) <= 1


# ── 표시 이름 ───────────────────────────────────────────────────────────────
def test_focus_stack_name_is_owner_scoped():
    """영문 'Focus' 가 코드XY 비축과 같다 — 말폰 로그는 '초점 맞추기', 코드XY 로그는 '비축'."""
    mal = _run(_team(MAL), max_turn=1)
    assert any("초점 맞추기 +1중첩" in ev.text for ev in mal.state.log if ev.actor == NAME)
    assert not any("비축" in ev.text for ev in mal.state.log)
    cxy = _run(_team(CODE_XY), max_turn=3)
    assert any("비축" in ev.text for ev in cxy.state.log)
