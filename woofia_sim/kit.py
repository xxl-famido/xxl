"""Resolve a character into a battle-ready kit.

Combines scraped data (``data/chars.json`` + ``data/skills.json``) with the
stat-scaling formula and the effect parser to produce a :class:`ResolvedKit`:
final ATK/HP for a chosen investment, plus parsed effects per skill slot at a
chosen skill level, with the rune (도장) toggle selecting ultimate vs sigil.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .effects import BUFF, MARKER, STACK, STAT_EX_EFFECT, TRIGGER, Effect, parse_skill_level
from .stats import (
    Investment,
    can_unlock_rune,
    levelable_passives,
    scale_atk_hp,
    unlocked_passives,
)

_DATA_DIR = Path(__file__).resolve().parents[1] / "data"

PASSIVE_SLOTS = ("passive0", "passive1", "passive2", "passive3", "passive4")
MAX_SKILL_LEVEL = 10


@lru_cache(maxsize=1)
def _load() -> tuple[dict, dict]:
    chars = json.loads((_DATA_DIR / "chars.json").read_text(encoding="utf-8"))
    skills = json.loads((_DATA_DIR / "skills.json").read_text(encoding="utf-8"))
    return chars, skills


@dataclass
class ResolvedSkill:
    """One skill slot resolved at a specific level."""

    slot: str
    name: str
    cd: int
    effects: list[Effect]


@dataclass
class ResolvedKit:
    """A character fully resolved for battle."""

    char_id: int
    name: str
    atk: int
    hp: int
    rarity: int
    kind: int          # ERoleKind (class): 1 Atk .. 5 Debuff
    element: int       # EProp: 1 Fire 2 Water 3 Wood 4 Light 5 Dark
    rune: bool
    skill_level: int
    basic: ResolvedSkill
    fatal: ResolvedSkill                       # ultimate, or sigil when rune on
    passives: list[ResolvedSkill] = field(default_factory=list)


def _tag(effects: list[Effect], owner: int, skill_kr: str) -> None:
    """Stamp each effect (recursively) with its source char + KR skill name."""
    for e in effects:
        e.owner = owner
        e.src_skill = skill_kr
        _tag(e.sub_effects, owner, skill_kr)


# ── 원본 eff 트리가 설명문과 다른 슬롯 ─────────────────────────────────────────────
# 엔진은 설명문(desc_en)을 파싱한다. 프리다 덤프의 실제 스킬 트리가 설명문과 다르면 데이터를 따른다(해석 사다리 1단계,
# 기록 mining/autonomy/interpretations/<id>.json). False 면 설명문 그대로 계산한다.
FOLLOW_DATA_TREE = True


def _reaper_follow_data(effects: list[Effect]) -> list[Effect]:
    """적월의 코드B(10445) passive2 「혈화 속 은신」 수확자 — 해석 10445-P2-reaper-data.

    설명문: 수확자 중 필살기 시 아군 전체 ATK +Y%(1턴) · 아군 전체 필살기 효과 +X%(1턴).
    원본 트리(1020 덤프): 수확자 묶음 53496 = [53506 공격 시 60% 데미지, 53526 필살기 시 → 53536 ATK +Y%, 53536].
    필살기 효과 +X% 줄(53546→53556)은 어떤 스킬도 참조하지 않는 고아 노드라 게임에서 실행될 길이 없다 → 뺀다.
    묶음 직속의 53536(지속 1턴)은 언제 걸리는지 데이터로 정해지지 않아(게이트 직속 버프 선례는 전부 지속 0 = 상시)
    더하지 않는다 — 대안(수확자 동안 아군 전체 ATK +Y%)은 해석 기록에 둔다."""
    out = []
    for e in effects:
        if e.kind == TRIGGER and e.condition == "on_ex" and e.stack_name \
                and any(s.kind == BUFF and s.target == "allies" and s.stat == STAT_EX_EFFECT for s in e.sub_effects):
            continue
        out.append(e)
    return out


# 클라우스(10450) 스택의 상한 — 상태 정의 데이터 값. 설명문은 【착한 아이 도장】의 상한을 적지 않고, 【나쁜 아이 명단】도
# 도장 패시브·파5 줄에는 상한이 없다. 그대로 두면 파서의 '상한 미표기 = 준 만큼' 규칙이 1~4중첩에서 막는다.
KLAUS_STACK_CAPS = {"Naughty List": 15, "Good Kid Stamp": 15}


def _klaus_stack_caps(effects: list[Effect]) -> list[Effect]:
    """클라우스(10450) — 해석 10450-P1-stamp-cap: 두 스택을 주는 모든 줄에 데이터의 상한을 싣는다."""
    for e in effects:
        if e.kind == STACK and e.magnitude > 0 and e.stack_name in KLAUS_STACK_CAPS:
            e.max_stacks = KLAUS_STACK_CAPS[e.stack_name]
        _klaus_stack_caps(e.sub_effects)
    return effects


DATA_TREE_FIXES = {
    (10445, "passive2"): _reaper_follow_data,
    (10450, "passive1"): _klaus_stack_caps,
    (10450, "passive4"): _klaus_stack_caps,
    (10450, "sigil"): _klaus_stack_caps,
}


def _resolve_slot(slot: str, slot_data: dict, level: int, owner: int = 0) -> ResolvedSkill:
    idx = max(0, min(level, MAX_SKILL_LEVEL) - 1)
    levels = slot_data.get("levels", {})
    entry = levels.get(str(idx)) or levels.get(str(len(levels) - 1)) or {}
    effects = parse_skill_level(entry.get("desc_en", ""), entry.get("params", {}))
    fix = DATA_TREE_FIXES.get((owner, slot)) if FOLLOW_DATA_TREE else None
    if fix is not None:
        effects = fix(effects)
    skill_kr = slot_data.get("name_kr") or slot_data.get("name_en", slot)
    _tag(effects, owner, skill_kr)
    return ResolvedSkill(
        slot=slot,
        name=slot_data.get("name_en", slot),
        cd=int(entry.get("cd", 0)),
        effects=effects,
    )


def resolve_kit(
    char_id: int,
    investment: Investment | None = None,
    skill_level: int | dict[str, int] = MAX_SKILL_LEVEL,
    rune: bool = False,
    atk_override: int | None = None,
    hp_override: int | None = None,
) -> ResolvedKit:
    """Build a battle-ready kit for one character.

    investment   : level/evo/compat etc.; defaults to the level cap (stats.MAX_LEVEL).
    skill_level  : 1..10 for every slot, or a per-slot dict keyed by slot name
                   (``basicAtk`` / ``ultimate`` / ``sigil`` / ``passive0``..).
                   Missing keys fall back to :data:`MAX_SKILL_LEVEL`.
    rune (도장)  : when True, the fatal slot uses ``sigil`` (룬필살기) if present.
                   Forced off below ★3, where the game has not unlocked it.
    *_override   : force final ATK/HP (e.g. the in-game displayed value).

    Star gating (see :mod:`.stats`): passives past ``unlocked_passives(evo)`` are
    dropped entirely, and those past ``levelable_passives(evo)`` are pinned to
    level 1. At the default ★5 nothing is gated.
    """
    chars, skills = _load()
    key = str(char_id)
    if key not in chars:
        raise KeyError(f"character {char_id} not in chars.json")
    meta = chars[key]
    char_skills = skills.get(key, {})

    inv = (investment or Investment()).normalized()
    atk, hp = scale_atk_hp(meta["baseATK"], meta["baseHP"], meta["rarity"], inv)
    if atk_override is not None:
        atk = atk_override
    if hp_override is not None:
        hp = hp_override

    # 슬롯별 레벨: 정수 하나면 전 슬롯 공통(기존 호출부 호환)
    if isinstance(skill_level, dict):
        levels = {k: int(v) for k, v in skill_level.items()}
        base_level = MAX_SKILL_LEVEL
    else:
        levels, base_level = {}, int(skill_level)
    lv_of = lambda slot: levels.get(slot, base_level)   # noqa: E731

    # 도장은 ★3부터 — UI가 막고 있어도 엔진에서 최종 판정한다
    rune = bool(rune) and can_unlock_rune(inv.evo)
    n_open = unlocked_passives(inv.evo)
    n_levelable = levelable_passives(inv.evo)

    basic = _resolve_slot("basicAtk", char_skills.get("basicAtk", {}), lv_of("basicAtk"), char_id)
    fatal_slot = "sigil" if (rune and char_skills.get("sigil")) else "ultimate"
    fatal = _resolve_slot(fatal_slot, char_skills.get(fatal_slot, {}), lv_of(fatal_slot), char_id)
    passives = [
        # 해방만 되고 레벨업이 막힌 패시브는 1레벨 고정
        _resolve_slot(s, char_skills[s], lv_of(s) if i < n_levelable else 1, char_id)
        for i, s in enumerate(PASSIVE_SLOTS)
        if i < n_open and char_skills.get(s)
    ]

    # The sigil holds an always-on "Sigil Passive:" section after its active
    # part; when rune is on, split it out and install it as a passive.
    if fatal_slot == "sigil":
        active: list[Effect] = []
        sigil_passive: list[Effect] = []
        seen_marker = False
        for eff in fatal.effects:
            if eff.kind == MARKER and (eff.raw or "").startswith("Sigil Passive"):
                seen_marker = True
                continue
            (sigil_passive if seen_marker else active).append(eff)
        fatal.effects = active
        if sigil_passive:
            passives.append(ResolvedSkill("sigilPassive", "Sigil Passive", 0, sigil_passive))

    return ResolvedKit(
        char_id=char_id,
        name=meta.get("name_kr") or meta.get("name_en") or key,
        atk=atk,
        hp=hp,
        rarity=meta["rarity"],
        kind=meta.get("class") or 0,
        element=meta.get("element") or 0,
        rune=rune,
        skill_level=lv_of("ultimate"),   # 대표값(표시용) — 슬롯별 레벨은 각 ResolvedSkill 이 이미 반영
        basic=basic,
        fatal=fatal,
        passives=passives,
    )
