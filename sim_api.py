"""Pure simulation API — shared by the local server (server.py) and the
static Pyodide build (browser). No HTTP; just data + meta/skills/run_sim."""
from __future__ import annotations

import json
import os
import random
from collections import defaultdict

from woofia_sim.engine import _kit_has_hp_gate
from woofia_sim.harness import CharSpec, default_priority, first_fatal_turn, run_team
from woofia_sim.altar import altar_season, resolve_altars, summarize as altar_summary, parse_sync_groups, parse_ult_policy
from woofia_sim.kit import resolve_kit
from woofia_sim.stats import (
    LEGACY_MAX_LEVEL,
    MAX_EVO,
    MAX_LEVEL,
    Investment,
    can_unlock_rune,
    levelable_passives,
    pevo_cap,
    scale_atk_hp,
    seal_limits,
    unlocked_passives,
)

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

"""Local web server for the WOOFIA simulator dashboard.

  python server.py        # then open http://localhost:8777

Serves the static dashboard/ and exposes:
  GET  /api/chars            -> all 34 characters (name, element, role, base stats)
  GET  /api/char/<id>        -> that character's skills at every skill level
  POST /api/simulate         -> run a battle for a team config, return result + log
No third-party deps (stdlib http.server only).
"""




ELEMENT = {0: ("무", "none"), 1: ("불", "fire"), 2: ("물", "water"),
           3: ("나무", "wood"), 4: ("빛", "light"), 5: ("어둠", "dark")}
ROLE = {1: "전사", 2: "수호", 3: "치유", 4: "보조", 5: "방해"}
SLOTS = ["basicAtk", "ultimate", "sigil", "passive0", "passive1",
         "passive2", "passive3", "passive4"]
# 고급 설정 타임라인의 행동 토큰 -> 엔진 액션. 엔진 _TOKEN_ACTION과 같은 어휘.
_ACTION_TOKEN = {"평": "basic", "궁": "fatal", "방": "defend"}
_TOKEN_KR = {"basic": "평", "fatal": "궁", "defend": "방"}   # 실행 결과를 UI 토큰으로
SLOT_KR = {"basicAtk": "평타", "ultimate": "필살기", "sigil": "룬 필살기",
           "passive0": "패시브1", "passive1": "패시브2", "passive2": "패시브3",
           "passive3": "패시브4", "passive4": "패시브5"}

_chars = json.load(open(os.path.join(DATA, "chars.json"), encoding="utf-8"))
_skills = json.load(open(os.path.join(DATA, "skills.json"), encoding="utf-8"))
_CHAR_IDS = sorted(int(k) for k in _chars)   # chars.json의 모든 캐릭터 (XXL 34 + XL 최유희 10303 등)

_INV = Investment(evo=5, compat=5)          # 최대 육성(레벨 기본값 = 상한)
_meta_cache: list | None = None


def _actions_per_turn(kit) -> int:
    """How many actions this char takes per turn = 1 + self 'once per turn' extra
    actions that come with every action (이태호 = 2). These consume 2 rotation tokens per turn.
    필살기 시에만 생기는 자기 추가 행동(코드XY)은 세지 않는다 — 엔진 base_actions 와 같은 함수."""
    from woofia_sim.engine import _self_extra_actions
    return 1 + _self_extra_actions(kit)


def _has_auto_extra(kit) -> bool:
    """자기 자신에게 '(only once per turn)' 없는 추가 행동을 주는 트리거 보유 여부.
    제토 도장(평타 50% 행동회복)처럼 확률·체이닝으로 매 평타마다 붙는 추가행동 — 엔진이
    자동 연속 발동하므로, 고급 설정 '기존 설정 불러오기'는 이 추가턴을 타임라인에 굳히면 안 된다."""
    from woofia_sim.effects import EXTRA_ACTION
    found = False

    def walk(effs):
        nonlocal found
        for e in effs:
            if (e.kind == EXTRA_ACTION and e.target == "self"
                    and "once per turn" not in (e.raw or "").lower()):
                found = True
            walk(e.sub_effects)
    for sl in [kit.basic, kit.fatal, *kit.passives]:
        walk(sl.effects)
    return found


def _grants_extra(kit) -> bool:
    """이 캐릭터가 '다른 아군'에게 추가 행동을 주는가(욱영 인접 행동 회복=필살 시 발동 패시브 · 임부언 P1 회복=필살 효과).
    연동 탭이 '방어/평타 → 받은 추가 행동에서 궁' 멤버에게 앵커가 추가 행동을 안 주는 경우를 미리 알려 주는 용도라
    슬롯을 가리지 않고 전부 훑는다(안내용 — 판정은 엔진이 한다)."""
    from woofia_sim.effects import EXTRA_ACTION

    def walk(effs) -> bool:
        for e in effs:
            if e.kind == EXTRA_ACTION and (e.target or "self") != "self":
                return True
            if walk(e.sub_effects):
                return True
        return False
    return any(walk(sl.effects) for sl in [kit.basic, kit.fatal, *kit.passives])


def _cd_defend_info(kit) -> dict:
    """방어 시 자신 필살 CD를 줄이는 메커니즘의 상세.

    반환: {"max": 최대감소량, "perStack": 스택당 감소량, "cap": 스택 캡, "stack": 스택명}
    히토하처럼 고정이면 perStack=0/cap=0/stack=None (max만 유효).
    모이루처럼 repeat(own:추격)로 감싸인 경우 스택당 감소량과 캡을 분리해 준다 —
    UI 플래너가 '아군 평타 수 → 실제 추격 중첩'으로 CD를 추정하려면 곱한 값(max)만으론 부족하다.
    """
    from woofia_sim.effects import CD_MOD, STACK
    caps: dict[str, int] = {}

    def collect(effs):
        for e in effs:
            if e.kind == STACK and e.stack_name and e.max_stacks:
                caps[e.stack_name] = max(caps.get(e.stack_name, 0), e.max_stacks)
            collect(e.sub_effects)
    for sl in [kit.basic, kit.fatal, *kit.passives]:
        collect(sl.effects)

    best = {"max": 0, "perStack": 0, "cap": 0, "stack": None}

    def walk(effs, under_defend, rep_stack):
        nonlocal best
        for e in effs:
            d = under_defend or (e.kind == "TRIGGER" and e.condition == "on_defend")
            rs = rep_stack
            if e.condition == "repeat" and e.repeat_stack:
                rs = e.repeat_stack.split(":")[-1]
            if e.kind == CD_MOD and e.target == "self" and e.magnitude < 0 and d:
                per = int(round(-e.magnitude))
                cap = caps.get(rs, 1) if rs else 1
                if per * cap > best["max"]:
                    best = {"max": per * cap, "perStack": per if rs else 0,
                            "cap": cap if rs else 0, "stack": rs}
            walk(e.sub_effects, d, rs)
    for sl in [kit.basic, kit.fatal, *kit.passives]:
        walk(sl.effects, False, None)
    return best


def _ally_cd_cut(kit) -> dict | None:
    """필살기 본문의 '아군 현재 필살 CD −N'(확정) — 하쿠이 '자신을 제외한 아군 전체 동료의 현재 필살기 CD 1 감소'.
    v2 플래너가 동료의 자동·직접 지정 줄을 이 감소만큼 당겨 그린다(엔진 자동 계획 당김과 같은 규칙, 해석 10444-AUTO-pull).
    → {"amt": N, "scope": "others"|"all"} | None. 트리거 아래·확률 효과·한 명 지정(임부언 1번 자리)은 대상이 아니다."""
    from woofia_sim.effects import CD_MOD
    for e in kit.fatal.effects:
        if (e.kind == CD_MOD and e.magnitude < 0 and e.chance >= 100
                and e.target in ("other_allies", "allies")):
            return {"amt": int(round(-e.magnitude)), "scope": "others" if e.target == "other_allies" else "all"}
    return None


def char_meta(cid: int) -> dict:
    c = _chars[str(cid)]
    kit = resolve_kit(cid, _INV, 10, True)
    el_kr, el_key = ELEMENT.get(kit.element, ELEMENT[0])
    cd = kit.fatal.cd
    first_fatal = first_fatal_turn(kit)   # 첫 필살 사용 가능 턴 = max(1, cd+1턴차 CD 변동+1) — auto_rotation 과 같은 공식
    apt = _actions_per_turn(kit)
    seal_low, seal_high = seal_limits(c["rarity"], kit.element)
    return {"id": cid, "name": c.get("name_kr", str(cid)),
            "element": el_kr, "elementKey": el_key, "role": ROLE.get(kit.kind, "?"),
            "atk": round(kit.atk), "hp": round(kit.hp),
            # 스펙 설정 패널이 슬라이더를 끌 때마다 서버를 왕복하지 않고 즉시 계산하도록
            # 원본값을 함께 내려준다. JS 쪽 공식은 tools/statcheck.js 가 파이썬과 대조한다.
            "baseATK": c["baseATK"], "baseHP": c["baseHP"], "rarity": c["rarity"],
            # 스펙 패널이 "패시브 3" 대신 실제 스킬 이름을 쓰도록 (상세 API를 또 부르지 않게)
            "skillNames": {s: (_skills.get(str(cid), {}).get(s, {}).get("name_kr")
                               or _skills.get(str(cid), {}).get(s, {}).get("name_en") or "")
                           for s in SLOT_KR},
            "priority": round(default_priority(cid, kit.kind, 1), 2),
            "fatalCd": cd, "firstFatal": first_fatal,
            # 제토: 전투당 1회 필살(cd≥30). UI가 기본을 '마지막 턴 1회'로 두고 궁 토글을 단일선택으로.
            "singleUlt": cd >= 30,
            # 제토·히토하: 확률·체이닝 자기 추가행동 보유(정보용). 실제 import 제외는 plan_probe seq의
            # per-행동 'x' 태그로 정밀 처리한다(외부 grant는 유지, 자기 체이닝만 제외).
            "autoExtra": _has_auto_extra(kit),
            # 필살기가 다른 아군에게 추가 행동을 주는가(욱영·임부언) — 연동 탭의 '추가 행동에서 궁' 안내용
            "grantsExtra": _grants_extra(kit),
            "actionsPerTurn": apt,
            # 도장 잠금해제를 끈 슬롯(육성 설정)의 턴당 행동 수 — 이태호의 턴당 2회는 도장 패시브에서 나온다.
            # UI 가 그 동료의 턴 칸 수를 엔진(base_actions)과 같게 맞추는 데 쓴다.
            "actionsPerTurnNoRune": _actions_per_turn(resolve_kit(cid, _INV, 10, False)) if apt > 1 else 1,
            # 도장 제련 한계(ATK+HP 합): sealLimit = 레벨 60 이하(6단계), sealLimitHigh = 61 이상(7단계)
            "sealLimit": seal_low, "sealLimitHigh": seal_high,
            # 방어 시 필살 CD 감소: max=최대감소량(히토하 1 · 모이루 3). 모이루처럼 스택 기반이면
            # perStack/cap이 실려, UI 플래너가 '아군 평타 수 → 실제 추격 중첩'으로 CD를 추정한다.
            "cdDefendReduce": _cd_defend_info(kit)["max"],
            "cdDefendPerStack": _cd_defend_info(kit)["perStack"],
            "cdDefendStackCap": _cd_defend_info(kit)["cap"],
            "hpSchedule": _kit_has_hp_gate(kit),  # 적 HP% 의존 (카라트) → 더미 HP 스케줄
            # 필살 시 아군 확정 CD 감소(하쿠이) — 플래너가 동료 줄을 당겨 그린다. 도장 유무와 무관(필살·도장 필살 모두 같은 줄)
            "allyCdCut": _ally_cd_cut(kit)}


def all_meta() -> list:
    global _meta_cache
    if _meta_cache is None:
        _meta_cache = [char_meta(c) for c in _CHAR_IDS]
    return _meta_cache


def char_skills(cid: int) -> dict:
    sk = _skills[str(cid)]
    out = []
    for slot in SLOTS:
        sd = sk.get(slot)
        if not sd:
            continue
        from woofia_sim.effects import resolve_placeholders
        levels = []
        for lv in range(10):
            e = sd["levels"].get(str(lv))
            if not e:
                continue
            levels.append({"cd": e.get("cd", 0),
                           "kr": resolve_placeholders(e.get("desc_kr", ""), e.get("params", {}))})
        out.append({"slot": slot, "slotKr": SLOT_KR.get(slot, slot),
                    "name": sd.get("name_kr", ""), "levels": levels})
    return {"id": cid, "skills": out}


_ACTION_KR = {"보통공격": "평", "필살기": "궁", "방어": "방"}


def plan_probe(cfg: dict) -> dict:
    """고급 설정 플래너용 경량 프로브 — 이 설정으로 각 턴에 '실제로' 무슨 일이 일어나는지만 돌려준다.

    UI가 행동 예산(추가 행동 부여 규칙)을 JS로 다시 구현하지 않게 하려는 것이 목적이다. 그 로직은
    엔진에만 두고, 플래너는 여기서 받은 실행 결과를 그대로 그린다. `run_sim`과 같은 cfg를 받되
    데미지 계산 결과·로그 상세는 버리고 타임라인만 추린다(확률 100% 고정 = 결정론).

    반환::

        {"turns": N,
         "team":  [{"position", "id", "name", "elementKey", "actionsPerTurn"}, ...],
         "plan":  {"4": {"seq": [{"p":5,"a":"궁"}, ...],          # 그 턴 실행 순서
                         "budget": {...}, "ultOk": [...],         # 예산 · 턴 시작 필살 가능
                         "cdOk": [...], "exec": [...]}, ...}}     # 항목별 실시간 쿨 · 실제 수행
    """
    probe = dict(cfg)
    probe["forceProc"] = True          # 결정론 — 프로브는 항상 같은 답을 줘야 한다
    probe["runs"] = 1
    probe["planner"] = True            # 턴별 행동 예산·필살 가능 정보까지 받는다
    probe["noBand"] = True             # 타임라인만 필요 → 편차 밴드(바닥/천장) 계산 생략(성능)
    probe["altarProcs"] = False        # 길드 제단 확률 CD감소는 보장이 아니다 → 계획은 '보장 CD'(402 +1만) 기준
    res = run_sim(probe)
    pos_of = {t["name"]: t["position"] for t in res["team"]}
    # 모든 턴을 미리 만들어 둔다 — 아무도 행동하지 않은 턴이 응답에서 빠지면 플래너가
    # 그 턴을 렌더할 수도, 실행 안 됨을 알릴 수도 없다.
    plan: dict[str, dict] = {str(t): {"seq": []}
                             for t in range(1, int(res["meta"]["turns"]) + 1)}
    seen_action: set[int] = set()
    for ev in res["log"]:
        token = _ACTION_KR.get(ev.get("kind") or "")
        if not token or ev["act"] in seen_action:
            continue
        seen_action.add(ev["act"])
        pos = pos_of.get(ev["actor"])
        if pos is None:                # 더미(적) 행동은 타임라인에 넣지 않는다
            continue
        slot = plan.setdefault(str(ev["turn"]), {"seq": []})
        entry = {"p": pos, "a": token}
        if ev.get("chain"):          # 제토 도장 체이닝 자동 추가행동 — 고급 설정 import에서 제외 표식
            entry["x"] = True
        slot["seq"].append(entry)
    pl = res.get("planner") or {}
    for t, slot in plan.items():       # 턴별 예산·필살 가능 정보를 타임라인에 붙인다
        slot["budget"] = (pl.get("budget") or {}).get(t, {})
        slot["ultOk"] = (pl.get("ultOk") or {}).get(t, [])
        slot["exec"] = (pl.get("exec") or {}).get(t)   # None = 그 턴은 기본 진행(전부 실행)
        slot["cdOk"] = (pl.get("cdOk") or {}).get(t)
    return {"turns": res["meta"]["turns"], "team": res["team"], "plan": plan}


_SKILL_SLOTS = ("basicAtk", "ultimate", "sigil",
                "passive0", "passive1", "passive2", "passive3", "passive4")


def _clamp(v, lo: int, hi: int, dflt: int) -> int:
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return dflt


def _spec_fields(m: dict) -> dict:
    """'캐릭터 스펙 설정'이 켜진 슬롯의 육성 값. 범위를 벗어난 입력은 잘라낸다.

    진화 단계 상한은 성급에 종속(``(evo+1)*5-1``, ★5는 0)이라 evo 를 먼저 확정한 뒤
    자른다. ``Investment.normalized()`` 가 한 번 더 막지만, 여기서 잘라야 UI 표시와
    엔진이 같은 값을 본다.
    """
    evo = _clamp(m.get("evo"), 0, MAX_EVO, MAX_EVO)
    spec = {
        "level": _clamp(m.get("level"), 1, MAX_LEVEL, MAX_LEVEL),
        "evo": evo,
        "pevo": _clamp(m.get("pevo"), 0, pevo_cap(evo), 0),
        "compat": _clamp(m.get("compat"), 0, 5, 5),
    }
    raw = m.get("skillLevels")
    if isinstance(raw, dict):
        lv = {s: _clamp(raw[s], 1, 10, 10) for s in _SKILL_SLOTS if s in raw}
        if lv:
            spec["skill_levels"] = lv
    return spec


def _parse_turn_damage(td, turns: int) -> list[float] | None:
    """cfg.turnDamage → 턴별 % 리스트(길이 turns). 꺼짐/전부 0이면 None. 값은 0~99로 클램프."""
    if not isinstance(td, dict) or td.get("on") is False:
        return None
    try:
        base = float(td.get("pct") or 0)
    except (TypeError, ValueError):
        base = 0.0
    base = max(0.0, min(99.0, base))
    per = td.get("per") if isinstance(td.get("per"), dict) else {}
    out: list[float] = []
    for t in range(1, max(1, int(turns)) + 1):
        v = per.get(str(t), per.get(t, base))
        try:
            v = float(v)
        except (TypeError, ValueError):
            v = base
        out.append(max(0.0, min(99.0, v)))
    return out if any(v > 0 for v in out) else None


def run_sim(cfg: dict) -> dict:
    # 길드 제단: {"on", "season", "floors":{"1":{"on","off":[id]}}, "groups":[…]} → 걸리는 제단 Id 목록(층 누적·별/달 부호 반영).
    # season 이 없으면 시즌 1(옛 기록·공유 코드·구버전 화면) — 새 화면은 항상 싣는다.
    # 미지정/off = [] → 엔진 경로 불변(회귀 기준). 보스 ATK·주는뎀·아군 받뎀 별 제단은 피격 모드에서만 작동.
    # 궁극기 사용 방식(team[].ult)·연동 그룹(cfg.sync, 구: altar.groups)은 제단과 무관하게 항상 받는다 —
    # 제단은 CD 를 바꾸는 여러 요인 중 하나일 뿐이라 제단 ON 에 묶어 두면 기능이 화면에서 사라졌다(사용자 피드백).
    altar_ids = resolve_altars(cfg.get("altar"))
    specs = []
    for m in cfg["team"]:
        spec_on = bool(m.get("specOn"))          # 스펙 설정을 켠 슬롯만 개별 육성 적용
        specs.append(CharSpec(
            int(m["id"]), skill_level=int(m.get("skill", 10)),
            # 꺼져 있으면 최대 육성(★5·Bond5·전 슬롯 10 = CharSpec 기본값). 레벨은 화면이 실어 보낸 상한을 쓰고,
            # 없으면 2.7 까지의 상한(60) — 상한이 오르기 전 화면·도구의 요청이 그때 결과를 그대로 낸다.
            **(_spec_fields(m) if spec_on else {"level": _clamp(m.get("level"), 1, MAX_LEVEL, LEGACY_MAX_LEVEL)}),
            # 스펙이 꺼져 있으면 풀육성 기준 = 도장 해제 상태
            rune=(bool(m.get("rune", True)) if spec_on else True),
            position=int(m["position"]),
            rotation=(m.get("rotation") or None),
            fed_action=(m.get("fedActions") or m.get("fedAction") or None),   # 이태호 임부언 fed 추가행동: 턴별 dict{turn:토큰}(신) 또는 단일 str(구)
            ally_ult_after=bool(m.get("allyUltAfter", False)),   # 욱영 토글
            priority=(float(m["priority"]) if m.get("priority") not in (None, "") else None),
            atk_bonus=int(m.get("sealAtk", 0) or 0), hp_bonus=int(m.get("sealHp", 0) or 0),
            **parse_ult_policy(m.get("ult"))))
    turns = int(cfg.get("turns", 30))
    # per-turn order override: {turn: [position,...]} -> {turn:[slot,...]}
    torders = {int(t): [int(p) - 1 for p in order]
               for t, order in (cfg.get("turnOrders") or {}).items()}
    # 고급 설정(명시 타임라인): {turn: [{"p":포지션, "a":"평|궁|방"}, ...]} -> {turn:[(slot, token)]}
    # 우선순위: 같은 턴에 turnPlans와 turnOrders가 함께 오면 **turnPlans가 이긴다**
    # (엔진 _ally_phase가 명시 타임라인을 먼저 처리하고 반환). 대시보드는 둘을 동시에 보내지 않는다.
    # 그 턴은 우선순위·턴계획을 모두 대체한다. 같은 캐릭이 여러 번 등장할 수 있고(추가 행동),
    # 엔진이 행동 예산으로 실행 가능 여부를 최종 판정한다.
    # 빈 목록은 '그 턴엔 아무도 행동하지 않음'이라는 유효한 지정이므로 버리지 않는다.
    # 알 수 없는 토큰은 빼지 않고 None으로 남긴다 — 빼면 exec 인덱스가 요청과 어긋난다.
    tplans: dict[int, list] = {}
    for t, seq in (cfg.get("turnPlans") or {}).items():
        try:
            turn = int(t)
            entries = []
            for e in (seq if isinstance(seq, list) else []):
                if not isinstance(e, dict):
                    entries.append((-1, None))
                    continue
                try:
                    pos = int(e["p"]) - 1
                except (KeyError, TypeError, ValueError):
                    pos = -1
                entries.append((pos, _ACTION_TOKEN.get(e.get("a"))))
            tplans[turn] = entries
        except (TypeError, ValueError):
            continue                        # 턴 키가 숫자가 아니면 그 항목만 버린다
    force = bool(cfg.get("forceProc", False))
    n_dummies = int(cfg.get("dummies", 1))
    # enemyHits: 숫자(개별 타격 횟수) 또는 "all"/"전체"(아군 전체 1회 동시 피격)
    _eh_raw = cfg.get("enemyHits", None)
    _eh = str(_eh_raw) if _eh_raw is not None else ""   # 미지정과 명시적 "0"을 구분
    enemy_aoe = _eh in ("all", "전체", "aoe")
    # 명시적 "0" = 적 공격 안 함(피격/반격 없음, 센티넬 -1) / "all" = 전체 동시피격(0) /
    # 그 외 N = 개별 N회 / 미지정("") = 0 = all (기존 폴백 유지)
    enemy_hits = -1 if _eh == "0" else (0 if enemy_aoe else int(_eh or 0))
    dummy_element = int(cfg.get("dummyElement", 0) or 0)   # 더미 속성 (0무·1불·2물·3나무·4빛·5어둠)
    hp10 = bool(cfg.get("hp10", False))                    # 체력 10% 모드 (더미 HP 고정, 카라트 저HP 게이트)
    # 피격 데미지 모드: 더미가 아군 피격 시 아군 최대HP의 n%(1~99) 데미지. 0/미지정=끔.
    inc = cfg.get("incomingHpPct")
    incoming_hp_pct = max(0, min(99, int(inc))) if inc not in (None, "", False) else 0
    # 턴 피해 모드: 매 턴 종료 시 아군 전체가 최대HP의 n% 피해(배리어 흡수·방어 50%·받뎀 적용, 반격 없음).
    # cfg.turnDamage = {"on":true, "pct":N, "per":{"턴":M,...}(고급: 턴별 개별값)} / 없음·off = 끔.
    turn_damage = _parse_turn_damage(cfg.get("turnDamage"), turns)
    # 턴 피해 대상 아군 수(1~5). 0/생존 수 이상 = 전체. 미만이면 HP% 높은 순(동률 랜덤).
    _tdh = (cfg.get("turnDamage") or {}).get("hits") if isinstance(cfg.get("turnDamage"), dict) else None
    try:
        turn_damage_hits = max(0, min(5, int(_tdh))) if _tdh not in (None, "", False) else 0
    except (TypeError, ValueError):
        turn_damage_hits = 0
    positions = [int(m["position"]) for m in cfg["team"]]
    # 연동(궁 맞추기) 그룹: cfg.sync 가 정본. 옛 기록/공유 코드는 altar.groups 에 실려 오므로 그것도 받는다.
    sync_raw = cfg.get("sync")
    if not isinstance(sync_raw, list) and isinstance(cfg.get("altar"), dict):
        sync_raw = cfg["altar"].get("groups")
    sync_groups = parse_sync_groups(sync_raw, positions)
    # 플래너 프로브(plan_probe)는 '보장되는 CD'로 계획을 세운다 — 제단 확률 CD감소는 설치하지 않는다.
    altar_procs = cfg.get("altarProcs", True) is not False
    # 평균 모드: 확률(난수) 판정은 시드마다 달라지므로 N회(다른 시드) 돌려 평균을 낸다.
    # 100% 모드는 결정론(모든 발동 성공)이라 1회면 충분.
    runs = 1 if force else max(1, min(int(cfg.get("runs", 50) or 50), 500))
    # 확률 모드는 매 실행마다 랜덤 시드 베이스로 진행 → 같은 설정도 매번 다른 전개(사용자 요청).
    # 100% 모드(force)는 시드 무관 결정론이라 영향 없음(재현이 필요하면 100% 모드 사용).
    # cfg["seed"](정수)를 주면 그 값으로 고정 재현 가능(선택). 미지정이면 엔트로피 랜덤.
    _seed = cfg.get("seed")
    # 100% 모드는 '결정론'이라고 문서화돼 있었지만, 적이 때릴 아군을 고르는 rng.sample 때문에
    # enemyHits가 숫자면 매 실행 결과가 1.5~2.6% 흔들렸다. force면 시드를 고정해 실제로 재현되게 한다.
    seed_base = (int(_seed) if _seed is not None and _seed != ""
                 else (0 if force else random.randrange(1 << 31)))

    states, run_totals, run_dps = [], [], []
    char_dmg: dict[int, float] = defaultdict(float)
    char_heal: dict[int, float] = defaultdict(float)
    char_bar: dict[int, float] = defaultdict(float)
    chart_acc: dict[int, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    dps_sum = 0.0
    for s in range(runs):
        res = run_team(specs, n_dummies=n_dummies, max_turn=turns, enemy_hits=enemy_hits,
                       turn_orders=torders, turn_plans=tplans, force_proc=force,
                       seed=seed_base + s, enemy_aoe=enemy_aoe,
                       dummy_element=dummy_element, hp10=hp10, incoming_hp_pct=incoming_hp_pct,
                       altar=altar_ids, sync_groups=sync_groups, altar_procs=altar_procs,
                       turn_damage=turn_damage, turn_damage_hits=turn_damage_hits)
        st = res.state
        states.append(st)
        run_totals.append(res.total_damage)
        run_dps.append(res.dps)
        dps_sum += res.dps
        for u in st.allies:
            cid = u._kit.char_id
            char_dmg[cid] += u.damage_dealt
            char_heal[cid] += u.healing_done
            char_bar[cid] += u.barrier_done
        for ev in st.log:
            if ev.detail and ev.detail.get("act") and not ev.detail.get("kind"):  # 데미지 hit만(힐/베리어 제외)
                chart_acc[ev.turn][ev.actor] += ev.amount

    avg_total = sum(run_totals) / runs
    rep = states[min(range(runs), key=lambda i: abs(run_totals[i] - avg_total))]  # 평균에 가장 가까운 런 = 로그 표본

    log = [{"turn": ev.turn, "actor": ev.actor, "actorId": ev.actor_id,
            "act": ev.action_id, "text": ev.text, "amount": round(ev.amount, 2),
            "detail": ev.detail, "srcId": ev.src_id, "srcSkill": ev.src_skill,
            "kind": ev.action_kind, "atkBy": ev.atk_by, "chain": ev.chain} for ev in rep.log]
    team = []
    for u in sorted(rep.allies, key=lambda x: x.slot):
        el_kr, el_key = ELEMENT.get(u.element, ELEMENT[0])
        team.append({"id": u._kit.char_id, "name": u.name, "position": u.slot + 1,
                     "element": el_kr, "elementKey": el_key, "role": ROLE.get(u.kind, "?"),
                     "atk": round(u.base_atk), "hp": round(u.max_hp),
                     "priority": round(u.priority, 2),
                     # 이 실행에서의 턴당 기본 행동 수(도장 잠금해제 반영) — 로그가 이를 넘는 행동만 추가 행동으로 표시
                     "actionsPerTurn": u.base_actions})
    char_units = {u._kit.char_id: u for u in rep.allies}
    per_char = []
    for cid, u in sorted(char_units.items(), key=lambda kv: -(char_dmg[kv[0]] + char_heal[kv[0]])):
        el_kr, el_key = ELEMENT.get(u.element, ELEMENT[0])
        avg_d = char_dmg[cid] / runs
        per_char.append({"id": cid, "name": u.name, "elementKey": el_key,
                         "role": ROLE.get(u.kind, "?"), "damage": round(avg_d, 2),
                         "share": round(avg_d / avg_total * 100, 1) if avg_total else 0,
                         "healing": round(char_heal[cid] / runs, 2), "barrier": round(char_bar[cid] / runs, 2)})
    chart = [{"turn": t, "total": round(sum(chart_acc[t].values()) / runs, 2),
              "byActor": {a: round(v / runs, 2) for a, v in chart_acc[t].items()}}
             for t in range(1, turns + 1)]
    std = (sum((x - avg_total) ** 2 for x in run_totals) / runs) ** 0.5 if runs > 1 else 0.0

    def _median(xs: list[float]) -> float:
        s = sorted(xs)
        n = len(s)
        return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2

    planner = None
    if cfg.get("planner"):
        # 포지션(1-based) 기준으로 변환 — UI가 그대로 쓰는 좌표계
        planner = {
            "budget": {str(t): {str(sl + 1): n for sl, n in b.items()}
                       for t, b in rep.turn_budget.items()},
            "ultOk": {str(t): sorted(sl + 1 for sl in ready)
                      for t, ready in rep.turn_ready.items()},
            # 명시 타임라인의 항목별 실행 여부 — 요청 순서와 인덱스가 1:1로 맞는다
            "exec": {str(t): [_TOKEN_KR.get(x) for x in m] for t, m in rep.turn_exec.items()},
            # 항목별 '그 시점' 필살 가능 — 턴 시작 스냅샷(ultOk)과 달리 같은 턴 안의 CD 변화를 반영
            "cdOk": {str(t): list(m) for t, m in rep.turn_cdok.items()},
        }
    # 편차 밴드: 확률 효과가 전혀 안 터진 바닥값(never_proc)과 전부 터진 천장값(force_proc).
    # 결정론이라 각 1회, 고정 시드(seed_base)로 재현 가능. 확률 효과가 없는 조합은 세 값이
    # 같아져 밴드 폭 0 = "안정적"이 바로 드러난다.
    # ※ 제토 도장 행동회복 체이닝은 천장에서도 실제 50%를 굴린다(무한 체이닝 방지, 기존 기조).
    #    따라서 제토 포함 팀의 천장은 "제토 외 전부 발동 + 제토 체이닝은 현실적 50%"이며
    #    엄밀한 상한은 아니다(운 좋은 개별 런은 이를 넘을 수 있음). 사용자 승인 예외.
    # 고정 시드(0..)라 재현 가능 — 평균(랜덤 seed_base)과 달리 밴드는 매번 같은 값이 나온다.
    def _band_run(seed, **flags):
        r = run_team(specs, n_dummies=n_dummies, max_turn=turns, enemy_hits=enemy_hits,
                     turn_orders=torders, turn_plans=tplans, seed=seed,
                     enemy_aoe=enemy_aoe, dummy_element=dummy_element, hp10=hp10,
                     incoming_hp_pct=incoming_hp_pct, altar=altar_ids,
                     sync_groups=sync_groups, altar_procs=altar_procs,
                     turn_damage=turn_damage, turn_damage_hits=turn_damage_hits, **flags)
        return r.total_damage, r.dps
    # noBand: 플래너 프로브(plan_probe)는 타임라인만 필요 → 밴드 생략(프로브 성능 보존).
    if cfg.get("noBand"):
        floor_total = ceil_total = floor_dps = ceil_dps = None
    else:
        # 바닥 = 확률 전혀 발동 안 함(never_proc). 천장 = 전부 발동(force_proc).
        # ※ 제토(10441) 도장 체이닝은 천장에서도 실제 50%만 굴린다(무한 체이닝 방지, 기존 기조).
        #    단일 시드는 체이닝 운에 따라 평균보다도 낮게 나올 수 있어, 천장은 고정 시드 여러 개
        #    중 최댓값으로 "체이닝이 잘 터진 최선"을 대표한다(제토의 높은 변동을 밴드 폭으로 정직히
        #    드러냄). 결정론(제토·enemyHits 변동 없음)이면 두 시드가 같아 1회로 확정.
        _BAND_K = 12
        floor_total, floor_dps = _band_run(0, never_proc=True)
        c0 = _band_run(0, force_proc=True)
        c1 = _band_run(1, force_proc=True)
        if abs(c0[0] - c1[0]) < 1e-6:                 # 결정론 → 1회로 충분
            ceil_total, ceil_dps = c0
        else:                                          # 변동(제토 체이닝 등) → 고정 시드 최댓값
            fr = [c0, c1] + [_band_run(s, force_proc=True) for s in range(2, _BAND_K)]
            ceil_total = max(t for t, _ in fr)
            ceil_dps = max(d for _, d in fr)
        # 표시 정합: 밴드가 항상 평균을 포함하도록 (제토 예외로 천장<평균이 되는 경우 보정)
        avg_dps = dps_sum / runs
        floor_total, ceil_total = round(min(floor_total, avg_total), 2), round(max(ceil_total, avg_total), 2)
        floor_dps, ceil_dps = round(min(floor_dps, avg_dps), 2), round(max(ceil_dps, avg_dps), 2)

    # 확률 쿨 감소 가정(궁극기 사용 방식 옵션): 적용 유닛이 있으면 앞당긴 궁 횟수와 그 가정이 실제로 모두 나올 확률.
    # 확률은 런마다 다를 수 있어(다른 확률 효과가 흐름을 바꿈) 평균을 낸다. 적용 유닛이 없으면 None(헤더 생략).
    cd_assist = None
    if any(u.cd_assist for u in rep.allies):
        def _run_prob(st) -> float:
            pr = 1.0
            for u in st.allies:
                pr *= u.cd_assist_prob
            return pr
        cd_assist = {
            "uses": round(sum(sum(u.cd_assist_uses for u in st.allies) for st in states) / runs, 2),
            "prob": round(sum(_run_prob(st) for st in states) / runs, 4),
            "units": [{"id": u._kit.char_id, "position": u.slot + 1, "uses": u.cd_assist_uses,
                       "prob": round(u.cd_assist_prob, 4)}
                      for u in sorted(rep.allies, key=lambda x: x.slot) if u.cd_assist],
        }
    out_meta = {"turns": turns, "total": round(avg_total, 2), "dps": round(dps_sum / runs, 2),
                     "totalFloor": floor_total, "totalCeil": ceil_total,
                     "dpsFloor": floor_dps, "dpsCeil": ceil_dps,
                     "order": [u.name for u in sorted(rep.allies, key=lambda x: x.priority)],
                     "runs": runs, "totalStd": round(std, 2),
                     "totalMin": round(min(run_totals), 2), "totalMid": round(_median(run_totals), 2),
                     "totalMax": round(max(run_totals), 2),
                     "dpsMin": round(min(run_dps), 2), "dpsMid": round(_median(run_dps), 2),
                     "dpsMax": round(max(run_dps), 2),
                     # 걸린 길드 제단(별 n·달 m·Id 목록) — 미사용이면 None (UI는 표시 생략)
                     "altar": ({**altar_summary(altar_ids, altar_season(cfg.get("altar"))), "groups": len(sync_groups)}
                               if altar_ids else None),
                     # 연동(궁 맞추기) 그룹 수 — 제단과 무관하게 결과 헤더에 표시(0 = 미사용)
                     "sync": len(sync_groups),
                     "cdAssist": cd_assist,
                     # 턴 피해 모드 요약(결과 헤더) — 균일이면 pct 하나, 턴별이면 min~max. 미사용=None
                     "turnDamage": ({"min": min(turn_damage), "max": max(turn_damage),
                                     "uniform": len(set(turn_damage)) == 1}
                                    if turn_damage else None)}
    return {"meta": out_meta, "team": team, "perChar": per_char, "chart": chart,
            "log": log, "planner": planner}
