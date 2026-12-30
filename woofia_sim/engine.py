"""Minimal deterministic turn-based combat engine (target-dummy mode).

Implements the core damage path:
  - fixed alternating turns: ally phase (slot order) then enemy phase, up to a
    turn cap (<= 30, the in-game max).
  - action selection: fatal when its cooldown is ready, else basic attack.
  - damage = ATK_eff x skill% x (1 + dmg_dealt%) x (1 + target dmg_taken%).
  - buffs/debuffs with durations and named stacks; on-attack/basic/ex triggers
    and stack-gated triggers fire registered sub-effects.

Buff combination rule (flagged for validation): ATK% and base-ATK% buffs are
summed (additive) on top of base ATK; dmg-dealt% and dmg-taken% are separate
multiplicative channels. Confirm against one observed in-game hit (see plan).
"""
from __future__ import annotations

import random
import re
from collections import Counter
from dataclasses import dataclass, field

from .effects import (
    BARRIER, BUFF, CC, CD_IMMUNE, CD_MOD, COND_DMG, DAMAGE, DEBUFF, EXTRA_ACTION, HEAL,
    MARKER, ENTER_DEFENSE, SELF_DAMAGE, LIFESTEAL, REVIVE, STACK, TRANSFORM, TRIGGER, STAT_ATK, STAT_BASE_ATK, STAT_ATK_FLAT,
    STAT_MAX_HP, STAT_BASE_MAX_HP,
    STAT_DMG_DEALT, STAT_DMG_TAKEN, STAT_DOT_TAKEN, STAT_DOT_DEALT,
    STAT_BASIC_DMG_DEALT, STAT_EX_EFFECT,
    STAT_TRIGGERED_EFFECT, STAT_HEAL_RECV, STAT_BAR_RECV, STAT_TYPE_ADV_DMG, STAT_DMG_TAKEN_EX,
    STAT_DMG_TAKEN_TRIG, STAT_DMG_TAKEN_FLAT, STAT_DMG_TAKEN_BIG, STAT_LIFESTEAL, SWITCH_COND, Effect,
)
from .kit import ResolvedKit
from .altar import TRIGGER_CLASS, altar_effects
from .names import kr, stat_kr

# action-specific outgoing-effect channel for each action type
_ACTION_EFF = {
    "basic": STAT_BASIC_DMG_DEALT,
    "ex": STAT_EX_EFFECT,
    "trigger": STAT_TRIGGERED_EFFECT,
}

# rotation token -> action; 평/공 = basic, 궁 = fatal, 방 = defend
_TOKEN_ACTION = {
    "평": "basic", "공": "basic", "b": "basic", "B": "basic",
    "궁": "fatal", "f": "fatal", "F": "fatal",
    "방": "defend", "d": "defend", "D": "defend",
}


def parse_rotation(spec: str) -> tuple[list[str], list[str]]:
    """Parse a rotation like '평평방궁|평방궁' -> (prefix actions, loop actions).

    Tokens before '|' run once; tokens after '|' repeat. With no '|', the whole
    sequence is the prefix and its last action repeats once exhausted.
    """
    def toks(part: str) -> list[str]:
        return [_TOKEN_ACTION[c] for c in part.strip() if c in _TOKEN_ACTION]
    if "|" in spec:
        head, tail = spec.split("|", 1)
        return toks(head), toks(tail)
    return toks(spec), []


# Rule (user-confirmed): any "trigger:" damage is a triggered skill (발동) and
# gets triggerEff (발동효과), regardless of which event fired it. The one
# exception is 이태호's 내기혼신 (Qi Surge: Tiger) extra hit on basic attack,
# which is judged as a basic attack (평타뎀, not 발동효과).
BASIC_JUDGED_STACKS = {"Qi Surge: Tiger"}
# 무명(10443) 불굴(Fearless) ≧1 '목표물에게 ATK 20%' · ≧3 '40%' — 스킬 텍스트 '보통 공격 시, 추가 효과'(이태호 내기혼신과
# 같은 문구)로 발동 스킬 효과가 아니라 보통 공격 피해로 판정된다(사용자 피드백, 2026-09-30). 같은 불굴 게이트의
# '=5 행동 시 65%'는 '발동'이라 제외 — 그래서 스택 전체가 아니라 보통 공격 이벤트(on_basic_attack)의 구독으로 한정한다.
BASIC_JUDGED_ON_BASIC = {"Fearless"}

# on_ex(필살기 발동 시) 추가 피해가 인게임에서 "필살기 데미지"로 취급되어 필살기 효과 증가
# (크로크라인 등 아군 필살기효과 버프)를 받는 캐릭터(char_id). 게임 스킬 텍스트에 "필살기
# 데미지로 간주" 문구가 빠져 있으나 실제로는 필살기 효과를 받는다(사용자 인게임 실측, 2026-09-14).
# ※ 리카노(10428)·던컨 찰스(10427)는 텍스트에 문구가 있어 파서가 force_action="ex"로 자동
#    처리하므로 여기 넣지 않는다. 문구 없는 다른 on_ex 추가딜(아누비로스·신리랑 등)은 텍스트
#    기준대로 발동효과 유지 — 이 집합에 캐릭터를 추가할 때는 인게임 실측 근거가 있어야 한다.
EX_JUDGED_ONEX_CHARS = {10437}   # 투명인간

# 한 행동의 공격·행동 트리거(_fire_attack · on_action)는 그 행동이 시작될 때 이미 있던 구독만 발동한다 —
# 행동 중에 새로 설치된 구독(예: 필살 본문이 아군 전체에 심는 '공격 시 …' 트리거)은 그 행동 자체에서는
# 발동하지 않고 다음 행동부터 발동한다. 기준은 행동 id(state.cur_action)이며 (유닛, 턴) 단위가 아니다:
# 같은 턴의 별개 행동(추가 행동·회복 행동·턴당 2행동)은 발동한다. 같은 구독의 재부여(갱신)는 최초 설치
# 행동 id 를 유지하므로, 이미 열린 창을 갱신하는 다음 행동에서는 발동한다.
# 엔진 처리(가정: 10301-SIG-same-action · 10301-SYN-10410). False 면 설치한 그 행동에서도 발동.
SKIP_SUBS_INSTALLED_THIS_ACTION = True   # [assumed: 10301-SIG-same-action]

# 지속 치료의 매 턴 치료는 설치 판정과 무관하게 '치료를 받을 때' 를 켜지 않는다(피드백 행 36).
# True 면 보통 공격·필살기가 설치한 지속 치료의 틱이 반응한다.
HOT_TICK_FIRES_HEAL_RECEIVED = False   # [feedback-confirmed: 10448-P4-heal-source]


def _trigger_src(caster: "Unit", sub: "Subscription") -> str:
    """트리거 데미지의 액션 판정.

    기본은 발동(발동효과 채널). 예외:
    - 내기혼신(Qi Surge: Tiger) = 평타 판정(평타뎀 채널).
    - 무명 불굴(Fearless) 게이트의 보통 공격 시 추가 효과 = 평타 판정(BASIC_JUDGED_ON_BASIC).
    - on_ex 추가 피해가 필살기 데미지로 취급되는 캐릭터(EX_JUDGED_ONEX_CHARS) =
      필살기(ex) 판정 → 필살기 효과 증가(크로크라인 등)를 받고 발동효과는 받지 않는다.
    """
    if sub.gate_stack in BASIC_JUDGED_STACKS:
        return "basic"
    if (sub.gate_stack in BASIC_JUDGED_ON_BASIC and sub.event == "on_basic_attack"
            and sub.effects and all(e.kind == DAMAGE for e in sub.effects)):   # 추가 효과 = 피해만(≧3 배리어 '발동'은 제외)
        return "basic"
    if (sub.event == "on_ex"
            and getattr(caster._kit, "char_id", 0) in EX_JUDGED_ONEX_CHARS
            and any(e.kind == DAMAGE for e in sub.effects)):
        return "ex"
    return "trigger"


def _half_turns(duration: int) -> int:
    """Convert a skill 'N turn' duration to half-turns (ally + enemy phases).

    A buff ticks once per phase, so 'N turns' = 2N half-turns from creation;
    the creating phase (ally vs enemy) sets the asymmetric expiry naturally.
    """
    return duration * 2 if duration > 0 else duration


def _adjacent_allies(center: "Unit", state: "BattleState") -> list["Unit"]:
    """욱영 '자신과 인접한 동료': 진형을 원형 링으로 보고 좌우 이웃을 반환(자신 제외).

    양 끝이 이어져 P1은 {P2, P5}, P5는 {P4, P1} — 사용자 인게임 확인.
    **빈 자리는 압축된다** — 채워진 슬롯만으로 링을 만든다. 예: P1/P3/P4/P5만 채운 상태에서
    욱영이 P1이면 이웃은 P3·P5이고 P4는 받지 못한다(P2가 비어 P3이 옆자리가 됨).
    이 압축 규칙도 사용자 인게임 확인(2026-08-01). 회귀는 스냅샷 plan_xuying_gap_ring이 고정한다.
    (아군 2명뿐이면 이웃은 1명, 1명이면 없음.)"""
    ring = sorted((u for u in state.team(center) if u.alive), key=lambda u: u.slot)
    n = len(ring)
    if n <= 1 or center not in ring:
        return []
    i = ring.index(center)
    idxs = {(i - 1) % n, (i + 1) % n}
    idxs.discard(i)
    return [ring[j] for j in idxs]


def _split_stack_names(name: str) -> list[str]:
    """Split a combined stack name "A, B, and C" into individual names (크로크라인의
    Stir-Fry/Slow Cook/Secret Spices). 개별 이름을 참조하는 게이트·소비와 매칭되게 한다.
    실제 리스트(대문자 시작 이름 + 'and' 접속)만 분리 — 숫자/% 포함 문자열(버프 설명 오파싱)은 그대로."""
    if re.search(r"\band\b", name) and not re.search(r"[%\d]", name):
        parts = [p.strip() for p in re.split(r",\s*and\s+|\s+and\s+|,\s+", name) if p.strip()]
        if len(parts) >= 2:
            return parts
    return [name]


@dataclass
class Buff:
    stat: str
    value: float
    turns: int          # remaining half-turns; -1 = permanent
    src: str = ""       # action label that applied it (basic/fatal/trigger/passive)
    key: int = 0        # effect-object id — same skill line refreshes; different lines coexist
    element: int = 0    # element-specific dmg-taken: only matching-element hits get it (0 = any)
    owner: int = 0      # source char id (for the buff-source drill-down)
    src_skill: str = "" # source KR skill name
    name: str = ""      # 이름 붙은 디버프의 표시 이름(열상)
    calc: dict | None = None   # 부여 시점 계산식 스냅샷(열상 고정 데미지 드릴다운: base·baseAtk·baseAtkEff·pct)


@dataclass
class Subscription:
    event: str
    effects: list[Effect]
    chance: float = 100.0
    gate_stack: str | None = None
    gate_count: int = 0
    param: int = 0          # every_turn period / on_turn turn number
    pos: int = 0            # required position (1-based) for position_periodic
    grantor: "Unit | None" = None   # who granted this sub (for buddy-granted triggers)
    target_gate_stack: str | None = None   # require the attack target to hold this stack
    target_gate_count: int = 0
    repeat_stack: str | None = None        # fire N times = enemies' total stacks of this
    need_team_barrier: bool = False        # only fire while ALL allies hold a barrier (오렘)
    need_self_barrier: bool = False        # only fire while THIS unit holds a barrier (오렘 충격역류 부여분)
    once: bool = False                     # "1회만 적용" — fires once per arm (모이루 보호막)
    armed: bool = True                     # once-sub: True until it fires; re-armed on re-grant
    consume_gate: bool = False             # 게이트를 행동시작 스냅샷(act_snap)으로 판정 (소모 트리거)
    self_hp_op: str | None = None          # 부여받은 유닛 자신의 HP% 게이트 (몽규 연쇄 구원): "ge"/"le"/"lt"/"eq"
    self_hp_val: float = 0.0               # self_hp_op 임계 %
    chain_action: bool = False             # 제토 도장: 체이닝 행동회복 — force 모드에서도 실제 확률(50%) 유지
    expires: int = -1                      # 남은 하프턴 수명(-1=영구). "방어 시 2턴간 평타 추가딜"(던컨)
                                           #   처럼 이벤트가 부여한 시한부 리스너. _tick_buffs가 감소·제거
    installed_action: int = -1             # 처음 설치된 행동 id(state.cur_action). 재부여(갱신)는 덮어쓰지 않는다
                                           #   — SKIP_SUBS_INSTALLED_THIS_ACTION 의 비교 기준
    per_turn: bool = False                 # "(only once per turn)" 트리거 — 턴당 1회만 발동(코드XY 파2: 행동 +1·CD −1 둘 다,
                                           #   원본 트리 805 제한이 두 효과에 각각 붙음 — 해석 10446-P1-action-cd-once)
    fired_turn: int = 0                    # per_turn 구독이 마지막으로 발동한 턴
    gate_eq: bool = False                  # 자기 스택 게이트 "= N" — 정확히 gate_count 중첩일 때만
    need_hit: bool = False                 # "target(s) hit" — 이번 행동 본문이 목표물에 피해를 줬을 때만(Unit.act_hits, 말폰 파5)

    def __post_init__(self) -> None:
        # 확률 트리거(제단 1012·1013 등) 아래의 CD 변동은 '확정 쿨'(Unit.cd_sure)에 넣지 않는다 — 표시해 둔다.
        if self.chance < 100:
            _mark_prob_cd(self.effects)


def _mark_prob_cd(effects: list[Effect]) -> None:
    for e in effects or []:
        if e.kind == CD_MOD:
            e._prob_cd = True          # type: ignore[attr-defined]
        _mark_prob_cd(e.sub_effects)


# site class/element name -> game id (ERoleKind / EProp)
# 전사 fighter=Atk / 수호 tank=Def / 치료 healer=Heal / 보조 support=Buff / 방해 vandal=Debuff
CLASS_ID = {"fighter": 1, "tank": 2, "healer": 3, "support": 4, "vandal": 5}
ELEMENT_ID = {"fire": 1, "water": 2, "wood": 3, "light": 4, "dark": 5}
_ELNAME = {1: "불", 2: "물", 3: "나무", 4: "빛", 5: "어둠"}


@dataclass
class Unit:
    name: str
    side: str                       # "ally" | "enemy"
    slot: int                       # battle position (0-4): dummy targets front, position passives
    base_atk: int
    max_hp: int
    hp: int
    is_dummy: bool = False
    priority: int = 0               # action order among allies (lower = acts first)
    kind: int = 0                   # ERoleKind (1 Atk/Fighter .. 5 Debuff/Vandal)
    element: int = 0                # EProp (1 Fire 2 Water 3 Wood 4 Light 5 Dark)
    fatal_cd: int = 0               # cooldown length of the fatal
    cd_remaining: int = 0           # turns until fatal is ready (0 = ready)
    extra_actions: int = 0          # pending extra actions this turn (외부 grant: 임부언/욱영 등 — materializable)
    chain_extra_actions: int = 0    # 제토 도장 확률·체이닝 자기 추가행동 — 자동 발동(계획에 안 굳힘)
    extra_granted: bool = False     # "gain action (once per turn)" already used
    base_actions: int = 1           # rotation-driven actions per turn (이태호 = 2)
    extra_basic: bool = False       # 이태호: actions beyond base_actions = 평타(기본) 또는 fed_action 지정
    fed_action: str = "평"          # 이태호 전용: 임부언 fed 추가행동 토큰(평/궁/방). 기본 평타=종전 동작(단일값 폴백)
    ally_ult_after: bool = False    # 욱영 전용 토글: ON이면 인접 아군이 욱영 궁 '전'엔 평타(궁 보류),
                                    #   욱영 궁 '후' 회복 행동으로 궁 → 욱영 버프 받고 필살 (배터리 최적화)
    fed_schedule: dict = field(default_factory=dict)  # 이태호: 턴별 fed 토큰 {turn: 평/궁/방} — 임부언 궁 턴마다 개별 지정
    turn_acts: int = 0              # actions taken this turn (reset each turn)
    auto_fatal_pending: bool = False  # 지정 궁이 쿨 미충족으로 불발 → 쿨 차는 대로 자동 발동 예약
    hold_fatal_stacks: set = field(default_factory=set)  # skip fatal while holding these
    feeds_position: int = 0          # fatal grants an extra action to this position's ally
    is_fed_carry: bool = False       # a feeder resets my CD -> fatal on every CD-ready action
    cd_immune: bool = False          # 제토: 외부(아군 피더)의 필살 CD 조작 차단 (자기 CD_MOD은 허용)
    cd_immune_turns: int = 0         # 시한부 CD 변동 면역(임부언 필살 → 포지션1 동료, 남은 half-turns). >0이면
                                     #   자기·아군·제단·확률(성공 가정 포함) CD_MOD 전부 무효. 필살 후 CD 재설정·턴 경과 충전은 허용
    single_ult: bool = False         # 제토: 전투당 1회 필살(cd≥30). 기본 로테는 마지막 턴에 자동 발동
    target_cond_dmg: list = field(default_factory=list)  # [(stack,+dmg%,owner,skill,hp_op,hp_val,count)] while target holds ≥count
    target_ex_scale: list = field(default_factory=list)  # 마타야 파세: [(stack,per_pct,owner,skill)] EX효과 += per_pct×target.stacks[stack]
    hp_cond_buffs: list = field(default_factory=list)   # 무명/몽규: [(stat,val,op,hp%,owner,skill)] 자기 HP% 게이트 정적버프 — _hp_ok 라이브 판정
    lifesteal: list = field(default_factory=list)       # 무명 파4: [(pct,op,hp%,owner,skill)] 직접 hit 피해의 pct% 자힐(op=None이면 무조건)
    rotation_prefix: list = field(default_factory=list)  # explicit action sequence
    rotation_loop: list = field(default_factory=list)
    action_idx: int = 0
    uk_defer_pending: bool = False   # (욱영 ally_ult_after ON) 보류한 궁 토큰을 회복행동에서 재소비할지 표시
    buffs: list[Buff] = field(default_factory=list)
    stacks: dict[str, int] = field(default_factory=dict)
    stack_turns: dict[str, int] = field(default_factory=dict)  # remaining half-turns; -1 = permanent
    gate_snap: dict | None = None   # stacks snapshot at action start (target-gate사 pre-action state)
    act_snap: dict | None = None    # actor's OWN stacks snapshot at action start (consume-gate용)
    act_hits: list = field(default_factory=list)  # 이번 행동 본문이 직접 피해를 준 대상(_record_hit, DoT 틱 제외) — need_hit 구독 판정
    barrier_snap: float | None = None  # 행동 시작 시 배리어 합 스냅샷 — 자기공격 배리어게이트가 "행동 전" 상태로 판정
                                       #  (평타가 부여한 배리어로 그 평타의 "배리어 보유 시" 추가타를 만족시키지 않게)
    subs: list[Subscription] = field(default_factory=list)
    damage_dealt: float = 0.0       # running total this battle
    healing_done: float = 0.0       # total heal output (incl. overheal; for comparison)
    barrier_done: float = 0.0       # total barrier granted
    barriers: list = field(default_factory=list)  # [[amount, half_turns, source], ...] 개별 만료(버프처럼 각자 수명). 합산=barrier 프로퍼티
    defending: bool = False  # 이번 턴 방어 상태(방어 액션 또는 다라완 필살 Enter Defense) → 받는 데미지 50% 감소
    barrier_pre_hit: float | None = None  # 직전 피격 '전' 배리어 합 (배리어 소모 표시용). None=이번 피격에 소모 없음
    barrier_absorbed: float = 0.0         # 직전 피격에서 배리어가 흡수한 양
    taunt_turns: int = 0            # 조롱: >0이면 적이 이 아군을 강제 타격 (쿠모야마)
    taunt_since: int = 0            # 조롱 획득 시점(state.cur_action 스냅) — 다수 조롱 시 먼저 건 캐릭터에 어그로 집중
    hots: list = field(default_factory=list)  # [target, per_turn, turns_left, calc, heal_trigger] heal-over-time (heal_trigger = 설치 판정이 보통 공격·필살기인가 — 틱 반응은 HOT_TICK_FIRES_HEAL_RECEIVED 가 함께 정한다)
    dots: list = field(default_factory=list)  # [target, pct, turns_left, owner, src_skill, cast_snapshot, effect_key] 지속딜(DoT)
    cond_buffs: list = field(default_factory=list)  # (stack,stat,value,owner,skill,scaled,thresh) while stacks≥thresh
    stack_caps: dict = field(default_factory=dict)  # stack_name -> max count (from its definition line)
    stack_dur: dict = field(default_factory=dict)   # stack_name -> 고유 수명(턴). 한 번이라도 duration>0로 정의되면 타이머 스택
    ran_p4_src: object = None        # 란(10426) P4 시너지: 이 동료가 공격하면 되먹일 란 유닛
    ran_p4_turns: int = 0            # 그 피드백 창의 남은 half-turns
    sleep_dmg: float = 0.0           # 수면(Sleep) 상태에서 받는 데미지 +x%(sleepBonusDamage). 첫 직접피격에 소비(각성)
    # ── 궁극기 사용 방식 (길드 제단 ON일 때 UI가 지정; 기본 'fixed' = 종전 동작) ──
    ult_mode: str = "fixed"          # fixed: 계획 턴, 미준비면 차는 즉시(pending) / strict: 계획 턴만, 미준비면 건너뜀
                                     # / asap: 준비되면 바로(계획의 궁 자리 무시)
    ult_keep_def: bool = True         # asap·sync 에서 계획의 '방어' 턴은 방어를 지킨다(False면 궁으로 덮음)
    sync_anchor: "Unit | None" = None  # 궁 맞추기: 이 앵커가 궁을 쓰는 턴에만 같이 궁 (mode 무시)
    sync_order: str = "before"       # before: 앵커 바로 앞에 행동 / after: 바로 뒤
    sync_miss: str = "wait"          # 앵커 궁 턴에 미준비면: wait=다음 앵커 궁까지 대기 / asap=준비되는 대로 쓰고 재동기
    sync_missed: bool = False         # sync_miss=asap 에서 놓친 상태(준비되면 발동) 표시
    sync_base: str = "fatal"          # 앵커 궁 턴의 내 기본 행동: fatal=같이 궁(종전) / defend / basic (궁 보류)
    sync_bonus_ult: bool = False      # 앵커가 궁으로 준 추가 행동에서 궁(준비돼 있으면). 부여는 '이미 행동한' 아군에게만
                                      # 들어가므로 앵커보다 먼저 행동(sync_order=before)해야 한다 — 파서가 강제
    sync_own: bool = False            # 앵커가 궁을 안 쓰는 턴엔 내 사용 방식(계획·asap 등)대로. False=그 턴엔 궁을 아낌(종전)
    # 확률 쿨 감소를 계획에 맞춰 성공으로 보기(궁극기 사용 방식 옵션). 켜진 유닛은 '확률 CD 감소' 트리거를 굴리지 않고
    # 감소 기회(cd_opps: [(확률%, 감소량)])로 적립한다. 계획·연동이 궁을 요구하는 행동에서 남은 쿨을 이 기회로 채울 수
    # 있으면 필요한 만큼만 성공한 것으로 보고 궁을 쓴다(_consume_cd_assist). 궁을 쓰면 기회는 비운다.
    cd_assist: bool = False
    cd_bank: int = 0                  # 적립된 감소량 합(직전 궁 이후)
    cd_opps: list = field(default_factory=list)
    cd_assist_uses: int = 0           # 가정한 성공으로 궁을 앞당긴 횟수
    cd_assist_prob: float = 1.0       # 가정한 성공들이 실제로 모두 나올 확률(곱)
    # 자동 계획의 '외부 확정 쿨 감소 당김'(하쿠이 '자신 제외 아군 필살 CD −1' 등, 해석 10444-AUTO-pull).
    #   auto_rot    = 사용자 계획 없이 harness.auto_rotation 의 표준 주기를 쓰는 유닛(특수 리듬 제외)
    #   cd_sure     = 확정 CD 변동만 반영한 쿨(제단 확률 감소 제외 — 플래너·프로브의 '보장 CD'와 같은 값)
    #   cd_ext_pull = 하쿠이 편성(state.team_cut)에서 직전 필살 이후 다른 동료의 확정 CD 감소를 받았거나, 1번 자리 캐리가
    #                 받은 추가 행동으로 필살해 쿨이 계획 주기 밖에서 새로 돌기 시작했다
    # 셋이 맞으면 계획의 보통 공격 자리에서도 확정 쿨이 차는 즉시 필살하고 로테이션 주기를 거기서 다시 센다(_take_action).
    auto_rot: bool = False
    cd_sure: int = 0
    cd_ext_pull: bool = False
    uk_defer_pull: bool = False       # 당긴 필살이 욱영 보류로 밀림 → 욱영이 준 회복(추가) 행동에서 필살
    died: bool = False                # 전투불능(HP 0) 이력 — 사망 로그 1회 표시·부활 대상 판별용

    @property
    def alive(self) -> bool:
        return self.hp > 0

    def die(self) -> None:
        """전투불능: HP 0 이하가 된 순간 호출. 임시 전투 상태를 비워 큐·타겟에서 이탈시킨다
        (배리어·버프·스택·조롱·방어·흡혈·HoT/DoT 제거). alive는 hp>0라 이후 자동 제외된다.
        부활(기리안) 전까지는 어떤 힐도 받지 않는다(힐은 alive 게이트).
        구독(subs, 캐릭터 고유 패시브 트리거)은 유지한다 — 전투 시작에만 설치되므로 지우면 부활 후
        캐릭이 반격·패시브를 영영 못 쓴다(부활의 목적이 무의미). 죽은 동안엔 타격·행동을 안 하니
        구독이 남아 있어도 발동하지 않는다."""
        self.hp = 0.0
        self.died = True
        self.barriers = []
        self.buffs = []
        self.cond_buffs = []
        self.hp_cond_buffs = []
        self.target_cond_dmg = []
        self.target_ex_scale = []
        self.lifesteal = []
        self.stacks = {}
        self.stack_turns = {}
        self.hots = []
        self.dots = []
        self.defending = False
        self.taunt_turns = 0
        self.cd_immune_turns = 0
        self.barrier_pre_hit = None
        self.barrier_absorbed = 0.0

    def revive(self, hp_pct: float) -> None:
        """부활: 최대HP의 hp_pct%로 되살린다(raw max_hp 기준 — 힐 상한·시작 HP와 동일). 버프는 없는
        상태(die에서 제거), 필살 게이지는 새로 충전(cd_remaining=fatal_cd). died를 내려 이후 재사망도
        정상 집계된다. 이번 턴 행동 큐는 턴 시작에 확정되므로 순서가 지났으면 다음 턴부터 행동한다."""
        self.hp = max(1.0, round(self.max_hp * hp_pct / 100, 2))
        self.died = False
        self.cd_remaining = self.fatal_cd
        self.cd_sure, self.cd_ext_pull, self.uk_defer_pull = self.fatal_cd, False, False
        self.cd_bank, self.cd_opps = 0, []
        self.turn_acts = 0
        self.auto_fatal_pending = False

    def _cond_val(self, val: float, n: int, scaled: bool) -> float:
        return val * n if scaled else val      # scaled = value per stack (열화질보 평타뎀+10%×N)

    @property
    def barrier(self) -> float:
        """현재 유효 배리어 = 만료되지 않은 모든 인스턴스 합. (개별 [amount, half_turns, source])"""
        return sum(b[0] for b in self.barriers if b[0] > 0)

    def absorb_damage(self, dmg: float, floor: float = 0.0) -> tuple[float, float]:
        """피격 데미지 흡수: 배리어(오래된 인스턴스부터) 먼저 소모 → 남은 건 HP.
        floor=0.0 이면 HP 0까지 내려간다(0 = 전투불능/이탈 — 호출부가 die() 처리).
        floor=1.0 이면 HP 1 미만으로 안 내려간다(사망 비활성 회귀 테스트 호환). 반환 (배리어흡수량, HP감소량)."""
        remaining, absorbed = dmg, 0.0
        for b in self.barriers:
            if remaining <= 0:
                break
            if b[0] <= 0:
                continue
            a = min(b[0], remaining)
            b[0] -= a; remaining -= a; absorbed += a
        self.barriers = [b for b in self.barriers if b[0] > 0]
        to_hp = 0.0
        if remaining > 0:
            to_hp = min(remaining, max(0.0, self.hp - floor))
            self.hp -= to_hp
        return absorbed, to_hp

    def _sum(self, stat: str) -> float:
        total = sum(b.value for b in self.buffs if b.stat == stat)
        # conditional self-buffs active only while their required stack count ≥ threshold
        for req, st, val, owner, skill, scaled, thresh in self.cond_buffs:
            n = self.stacks.get(req, 0)
            if st == stat and n >= thresh:
                total += self._cond_val(val, n, scaled)
        # 자기 HP% 게이트 정적버프(무명 HP≦50% 평타뎀+30%) — 판정 시점 현재 HP로 라이브 평가.
        # _hp_ok는 raw max_hp 기준(max_hp_eff 아님) → _sum 재귀 없음.
        for st, val, op, hv, owner, skill in self.hp_cond_buffs:
            if st == stat and _hp_ok(self, op, hv):
                total += val
        return total

    def _hp_cond_label(self, op: str, hv: float) -> str:
        return ("HP≦" if op in ("le", "lt") else "HP≧") + f"{hv:g}%"

    def _dmg_taken_cond_comps(self) -> list:
        """받뎀% 조건버프 컴포넌트(스택당 받뎀 · HP 게이트 받뎀) — incoming_mult 합산 + 피격 분해표시용.
        무명 파1 '불굴 1중첩당 받뎀+7%'는 per_stack cond_buff, 몽규 파4 'HP≦50% 받뎀-11%'는 hp_cond."""
        out = []
        for req, st, val, owner, skill, scaled, thresh in self.cond_buffs:
            n = self.stacks.get(req, 0)
            if st == STAT_DMG_TAKEN and n >= thresh:
                out.append({"v": round(self._cond_val(val, n, scaled), 2), "by": owner, "skill": skill,
                            "cond": f"{kr(req)}×{n}" if scaled else kr(req)})
        for st, val, op, hv, owner, skill in self.hp_cond_buffs:
            if st == STAT_DMG_TAKEN and _hp_ok(self, op, hv):
                out.append({"v": round(val, 2), "by": owner, "skill": skill, "cond": self._hp_cond_label(op, hv)})
        return out

    def _comp(self, stat: str, element: int = 0) -> list:
        """Components of a stat for the damage breakdown: [{v, by(charId), skill}]."""
        out = []
        for b in self.buffs:
            if b.stat == stat and (b.element == 0 or b.element == element):
                out.append({"v": round(b.value, 2), "by": b.owner, "skill": b.src_skill,
                            "el": _ELNAME.get(b.element, "") if b.element else ""})
        for req, st, val, owner, skill, scaled, thresh in self.cond_buffs:
            n = self.stacks.get(req, 0)
            if st == stat and n >= thresh:
                out.append({"v": round(self._cond_val(val, n, scaled), 2), "by": owner,
                            "skill": skill, "cond": kr(req)})
        for st, val, op, hv, owner, skill in self.hp_cond_buffs:
            if st == stat and _hp_ok(self, op, hv):
                out.append({"v": round(val, 2), "by": owner, "skill": skill,
                            "cond": self._hp_cond_label(op, hv)})
        return out

    def max_hp_eff(self) -> float:
        """유효 최대 HP = base × (1 + Σ 기초MaxHP%) × (1 + Σ MaxHP%). ATK 공식 미러.
        데미지 시뮬은 HP버프를 대개 무시하지만, 배리어/힐이 MaxHP% 기준일 때(다라완 파4·오렘)
        HP버프가 배리어 크기=딜에 영향 → 여기서만 반영."""
        return self.max_hp * (1 + self._sum(STAT_BASE_MAX_HP) / 100) * (1 + self._sum(STAT_MAX_HP) / 100)

    def base_atk_eff(self) -> float:
        """기초 ATK = base × (1 + Sum base-ATK%).  Only base-ATK% buffs count;
        regular ATK% buffs do NOT. Used by "ATK +X% of own base ATK" buffs."""
        return self.base_atk * (1 + self._sum(STAT_BASE_ATK) / 100)

    def atk_eff(self) -> float:
        """Aggregated ATK (confirmed in-game rule).

        base-ATK% and ATK% are distinct channels that multiply; flat ATK adds
        last::

            ATK = base x (1 + Sum base-ATK%) x (1 + Sum ATK%) + Sum flat
        """
        atk_rate = self._sum(STAT_ATK) / 100
        flat = self._sum(STAT_ATK_FLAT)
        return self.base_atk_eff() * (1 + atk_rate) + flat

    def outgoing_mult(self, action: str, target: "Unit | None" = None) -> float:
        """Attacker-side multiplier: damage-dealt% x action-effect% (separate channels).

        Includes conditional damage-dealt% that applies only while the attack
        target holds a required status (e.g. Command Callout / 전술 호령).
        """
        dd = self._sum(STAT_DMG_DEALT)
        for entry in self.target_cond_dmg:
            if _tcd_active(entry, target):
                dd += entry[1]
        m = 1 + dd / 100
        eff_channel = _ACTION_EFF.get(action)
        if eff_channel:
            eff = self._sum(eff_channel)
            if eff_channel == STAT_EX_EFFECT and target is not None:
                eff += self._target_ex_sum(target)   # 마타야: 목표물 파세 중첩당 필살기효과
            m *= 1 + eff / 100
        return m

    def _target_ex_sum(self, target: "Unit") -> float:
        """목표물 스택 수에 비례하는 필살기효과 가산 합(마타야 파세). 대상 없으면 0."""
        return sum(pct * target.stacks.get(name, 0)
                   for name, pct, _owner, _skill in self.target_ex_scale)

    def incoming_mult(self, attacker_element: int = 0) -> float:
        """Target-side multiplier from damage-taken% debuffs. 게임은 일반 받뎀증
        (GetDamagedBonusRate)과 속성 받뎀증(GetPropertyDamageRate·propertyBeDamagedEffect)을
        별개 채널로 두고 곱한다(곱연산). 속성 받뎀증은 공격자 속성이 맞을 때만 적용."""
        generic = sum(b.value for b in self.buffs if b.stat == STAT_DMG_TAKEN and b.element == 0)
        # 조건부 받뎀(무명 불굴 중첩당 +7% · 몽규 HP≦50% -11%)은 일반 채널에 합산 — buffs만 읽던 이전엔 무시됐다.
        generic += sum(c["v"] for c in self._dmg_taken_cond_comps())
        prop = sum(b.value for b in self.buffs if b.stat == STAT_DMG_TAKEN
                   and b.element != 0 and b.element == attacker_element)
        return max(0.0, (1 + generic / 100) * (1 + prop / 100))

    def support_mult(self, action: str) -> float:
        """Heal/barrier scale with the action-effect channel only (평타뎀/EX효과/
        발동효과) — healers receive 보통공격뎀증·필살기효과 on their heal/barrier.
        Damage-dealt% (주는딜) is damage-specific and does NOT apply."""
        eff_channel = _ACTION_EFF.get(action)
        return 1 + self._sum(eff_channel) / 100 if eff_channel else 1.0

    def support_detail(self, action: str) -> str:
        eff_stat = _ACTION_EFF.get(action, "")
        eff = self._sum(eff_stat) if eff_stat else 0
        if eff:
            label = {"basic": "평타뎀", "ex": "EX효과", "trigger": "발동효과"}.get(action, "효과")
            return f"{label}+{eff:.0f}%"
        return "버프없음"

    def outgoing_detail(self, action: str, target: "Unit | None") -> str:
        """Human-readable breakdown of the outgoing-damage channels."""
        parts = []
        dd = self._sum(STAT_DMG_DEALT)
        if dd:
            parts.append(f"주는딜+{dd:.0f}%")
        for entry in self.target_cond_dmg:
            if _tcd_active(entry, target):
                stack = entry[0]
                label = kr(stack) if stack else (f"HP<{entry[5]:g}%" if entry[4] == "lt" else f"HP≥{entry[5]:g}%")
                parts.append(f"{label}+{entry[1]:.0f}%")
        eff_stat = _ACTION_EFF.get(action, "")
        eff = self._sum(eff_stat) if eff_stat else 0
        if eff_stat == STAT_EX_EFFECT and target is not None:
            eff += self._target_ex_sum(target)      # 마타야: 목표물 파세 중첩당 필살기효과
        if eff:
            label = {"basic": "평타뎀", "ex": "EX효과", "trigger": "발동효과"}.get(action, "효과")
            parts.append(f"{label}+{eff:.0f}%")
        return ", ".join(parts) if parts else "버프없음"


@dataclass
class LogEvent:
    turn: int
    actor: str
    text: str
    amount: float = 0.0
    action_id: int = 0       # groups events from one _take_action call
    actor_id: int = 0        # source char id (for the icon)
    detail: dict | None = None   # structured damage breakdown (for the drill-down)
    src_id: int = 0          # the skill-owner char id (for buff/stack source click)
    src_skill: str = ""      # the source KR skill name
    action_kind: str = ""    # 행동 종류: 필살기 / 보통공격 / 방어 / 패시브 / 피격 (그룹 라벨)
    atk_by: str = ""         # 피격 그룹: 공격한 적(더미) 이름
    chain: bool = False      # 제토 도장 확률 체이닝으로 나간 자동 추가행동 — 고급 설정 import 제외용


@dataclass
class BattleState:
    allies: list[Unit]
    enemies: list[Unit]
    turn: int = 0
    max_turn: int = 30
    log: list[LogEvent] = field(default_factory=list)
    rng: random.Random = field(default_factory=lambda: random.Random(0))
    unapplied: Counter = field(default_factory=Counter)   # parsed-but-not-applied effects
    enemy_hits: int = 0          # allies the enemy hits per turn (0 = all, by slot order)
    enemy_aoe: bool = False       # 전체공격: 적이 아군 전체를 1회 동시 피격 (조롱 무관, 반격 아군당 1회)
    turn_orders: dict = field(default_factory=dict)   # {turn:[slot,...]} per-turn action-order override
    # 편성에 '필살 시 아군 확정 CD 감소' 동료(하쿠이)가 있다 — 자동 계획 당김(10444-AUTO-pull)은 이때만 켜진다(없으면 종전과 같다)
    team_cut: bool = False
    turn_budget: dict = field(default_factory=dict)   # {turn:{slot:행동 가능 횟수}} — 플래너 사전 차단용
    turn_ready: dict = field(default_factory=dict)    # {turn:[필살 가능 slot]} — 그 턴 시작 시 쿨 상태
    turn_cdok: dict = field(default_factory=dict)     # {turn:[항목별 '그 시점' 필살 가능 여부]} — 같은 턴
                                                      #   안의 방어·CD감소로 쿨이 풀리는 걸 반영한다
                                                      #   (턴 시작 스냅샷만으론 그 수를 못 본다)
    turn_exec: dict = field(default_factory=dict)     # {turn:[항목별 실제 수행 행동|None]} — 명시 전용.
                                                      #   추가 행동을 부여 '이전'에 배치하면 그 시점엔
                                                      #   예산이 없어 건너뛴다 — 그걸 UI에 정확히 알린다
    turn_plans: dict = field(default_factory=dict)    # {turn:[(slot, "basic"/"fatal"/"defend"), ...]}
                                                      #   고급 설정의 명시 타임라인. 그 턴은 우선순위·
                                                      #   로테이션 대신 이 목록을 그대로 실행한다.
    cur_action: int = 0          # incremented per _take_action; stamped on each event
    cur_actor_id: int = 0
    cur_action_kind: str = ""    # 필살기 / 보통공격 / 방어 / 패시브 / 피격 — 현재 행동 종류
    cur_atk_by: str = ""         # 피격 그룹: 현재 공격 중인 적(더미) 이름
    cur_action_chain: bool = False   # 지금 실행 중인 행동이 제토 도장 체이닝 자동 추가행동인가
    force_proc: bool = False      # 확률 100% 모드: 모든 확률 판정을 무조건 성공으로 (천장값)
    never_proc: bool = False      # 확률 0% 모드: 모든 확률(<100%) 판정을 무조건 실패로 (바닥값).
                                  # force_proc과 대칭. 둘 다 켜지면 never_proc 우선(차단).
    hp_schedule: bool = False     # 카라트 등 HP게이트 캐릭 동반 시 더미 HP% 4등분 스케줄
    hp10: bool = False            # 체력 10% 모드: 더미 HP를 매 턴 10%로 고정 (저HP 게이트 전부 발동)
    incoming_hp_pct: int = 0      # >0이면 더미가 아군 피격 시 아군 최대HP의 n% 데미지(배리어 흡수)
    turn_damage: list | None = None   # 턴 피해 모드: 턴별 아군 전체 최대HP n%(index=turn-1). None=끔. 무명 저체력 게이트용
    turn_damage_hits: int = 0     # 턴 피해가 때리는 아군 수(1~5). 0/생존 수 이상 = 전체. 미만이면 HP% 높은 순 우선(동률 랜덤)
    allow_death: bool = True      # HP 0 = 전투불능/이탈(기리안 부활). False면 HP 1 하한(종전 동작 — 회귀 골든 호환)
    dummy_element: int = 0        # 더미 속성 (EProp: 0무·1불·2물·3나무·4빛·5어둠) — 상성 배율용
    altar_active: list = field(default_factory=list)   # 이번 전투에 걸린 길드 제단 Id (meta 표시용)
    altar_effects: list = field(default_factory=list)  # 주입한 제단 Effect 객체 보관 — 버프 키(id) 안정화
    altar_procs: bool = True      # False = 제단 확률 트리거(1012·1013 CD감소 등) 미설치 — 플래너 프로브의 '보장 CD' 기준
    turn_basics: set = field(default_factory=set)   # 이번 턴 평타한 아군 char_id (다양수이 협동)
    turn_exes: set = field(default_factory=set)     # 이번 턴 필살 쓴 아군 char_id
    coord_fired: set = field(default_factory=set)   # 이번 턴 이미 발동한 협동 트리거 id
    random_pick: "Unit | None" = None               # 마지막 '랜덤 적' 대상 — 같은 효과의 뒤 절("그 적에게")이 다시 쓴다

    def team(self, unit: Unit) -> list[Unit]:
        return self.allies if unit.side == "ally" else self.enemies

    def foes(self, unit: Unit) -> list[Unit]:
        return self.enemies if unit.side == "ally" else self.allies

    def record(self, actor: str, text: str, amount: float = 0.0, detail: dict | None = None,
               src_id: int = 0, src_skill: str = "") -> None:
        self.log.append(LogEvent(self.turn, actor, text, amount, self.cur_action,
                                 self.cur_actor_id, detail, src_id, src_skill,
                                 self.cur_action_kind, self.cur_atk_by, self.cur_action_chain))


# 매 행동마다 붙는 자기 추가 행동(이태호 "행동 시 행동 +1(턴당 1회)")만 '턴당 기본 행동 수'로 센다. 필살기 시·보통 공격 시처럼
# 특정 행동에서만 생기는 자기 추가 행동(코드XY "필살기 시 행동 +1(턴당 1회)")은 그 행동을 했을 때만 받는 추가 행동이다.
_EVERY_ACTION_EVENTS = (None, "", "on_action", "on_battle_start")


def _self_extra_actions(kit: ResolvedKit) -> int:
    """Count self 'gain N action (once per turn)' grants that come with EVERY action (이태호 = 1 -> 2 actions/turn)."""
    total = 0

    def walk(effs, cond=None):
        nonlocal total
        for e in effs:
            if (e.kind == EXTRA_ACTION and e.target == "self" and "once per turn" in (e.raw or "").lower()
                    and cond in _EVERY_ACTION_EVENTS):
                total += int(e.magnitude)
            walk(e.sub_effects, e.condition if e.kind == TRIGGER else cond)
    for sl in [kit.basic, kit.fatal, *kit.passives]:
        walk(sl.effects)
    return min(total, 3)


def make_unit_from_kit(kit: ResolvedKit, slot: int, priority: int | None = None) -> Unit:
    self_extra = _self_extra_actions(kit)   # 이태호: 1 -> base 2 actions, extras forced 평타
    return Unit(
        name=kit.name, side="ally", slot=slot, priority=slot if priority is None else priority,
        # 전투 HP 풀 = kit HP — 기초 최대 HP% 패시브는 max_hp_eff(최대HP 기준 수치)에만 반영(전역 단순화)
        # [assumed: 10301-HP-pool-scale] [assumed: 10444-HP-pool-scale]
        base_atk=kit.atk, max_hp=kit.hp, hp=kit.hp,
        kind=kit.kind, element=kit.element,
        # ultimate gauge starts empty: fatal must charge fatal_cd turns first
        fatal_cd=kit.fatal.cd, cd_remaining=kit.fatal.cd, cd_sure=kit.fatal.cd,
        base_actions=1 + self_extra, extra_basic=self_extra > 0,
    )


def _kit_has_team_cd_cut(kit) -> bool:
    """필살 본문에 '아군 현재 필살 CD −N'(확정, 다수 대상)이 있는가 — 하쿠이. sim_api._ally_cd_cut 과 같은 조건."""
    return any(e.kind == CD_MOD and e.magnitude < 0 and e.chance >= 100 and e.target in ("other_allies", "allies")
               for e in kit.fatal.effects)


def _kit_has_cd_immune(kit) -> bool:
    """제토: 스킬 텍스트에 'Immune to ... CD ...' 표식이 있으면 외부(아군 피더)의 필살 CD 조작 불가."""
    def walk(effs):
        for e in effs:
            raw = e.raw or ""
            if e.kind == MARKER and raw.startswith("Immune to") and "CD" in raw:
                return True
            if walk(e.sub_effects):
                return True
        return False
    for sl in [kit.basic, kit.fatal, *kit.passives]:
        if walk(sl.effects):
            return True
    return False


def _kit_has_hp_gate(kit) -> bool:
    """True if any of this kit's effects gate on the target's HP% (카라트)."""
    def walk(effs):
        for e in effs:
            if e.target_hp_op or (e.kind == COND_DMG and e.target_hp_op):
                return True
            if walk(e.sub_effects):
                return True
        return False
    return any(walk(sl.effects) for sl in [kit.basic, kit.fatal, *kit.passives])


def _hp_sched_pct(turn: int, max_turn: int) -> float:
    """카라트용 더미 HP% 스케줄: 전체 턴 4등분 — Q1 ≥75%(게이트0)·Q2 50~75%(1)·
    Q3 25~50%(2)·Q4 <25%(3+추가타). 각 구간 중앙값을 쓴다."""
    q = (turn - 1) / max(1, max_turn)
    if q < 0.25:
        return 0.875
    if q < 0.50:
        return 0.625
    if q < 0.75:
        return 0.375
    return 0.125


def make_dummy(slot: int, hp: int = 10**9) -> Unit:
    return Unit(name=f"더미{slot+1}", side="enemy", slot=slot,
                base_atk=0, max_hp=hp, hp=hp, is_dummy=True)


# ---- effect resolution --------------------------------------------------

def _resolve_targets(effect: Effect, caster: Unit, state: BattleState,
                     current_target: Unit | None, grantor: Unit | None = None) -> list[Unit]:
    t = effect.target
    if t == "self":
        return [caster]
    if t == "grantor":          # "X's base ATK ..." granted to a buddy -> buffs X
        return [grantor or caster]
    if t == "self_and_grantor":  # "to self and <grantor>" — 실행자 + 부여자 둘 다 (다라완 파2: 아군 방어→자신+다라완 배리어)
        return [caster] + ([grantor] if grantor and grantor is not caster else [])
    if t == "allies":
        return [u for u in state.team(caster) if u.alive]
    if t == "adjacent":              # 욱영: '자신과 인접한 동료' — 원형 링 이웃(끝은 반대편 끝으로 감쌈), 자신 제외.
        return _adjacent_allies(caster, state)
    if t == "other_allies":          # 하쿠이 필살 '자신을 제외한 아군 전체' — 살아 있는 아군 중 시전자 제외
        return [u for u in state.team(caster) if u.alive and u is not caster]
    if t.startswith("allies_"):
        living = [u for u in state.team(caster) if u.alive]
        sub = t.split("_", 1)[1]
        if sub in CLASS_ID:
            return [u for u in living if u.kind == CLASS_ID[sub]]
        if sub in ELEMENT_ID:
            return [u for u in living if u.element == ELEMENT_ID[sub]]
        return living
    if t == "ally_lowest_hp":
        living = [u for u in state.team(caster) if u.alive]
        return [min(living, key=lambda u: u.hp / u.max_hp)] if living else []
    if t.startswith("position_"):    # ally at a specific battle position (1-based slot)
        slot = int(t.split("_", 1)[1]) - 1
        return [u for u in state.team(caster) if u.alive and u.slot == slot]
    if t == "all_enemies":
        return [u for u in state.foes(caster) if u.alive]
    if t == "target":
        # 리카노 조롱(적): 적이 조롱 보유 시 단일 타격은 그 적으로 딜집중
        taunted = next((u for u in state.foes(caster) if u.alive and u.taunt_turns > 0), None)
        if taunted:
            return [taunted]
        if current_target and current_target.alive:
            return [current_target]
        foes = [u for u in state.foes(caster) if u.alive]
        return [foes[0]] if foes else []
    if t == "random_enemy":      # '적군 랜덤 목표물' — 살아 있는 적 중 1명(조롱 적이 있으면 단일 타격 규칙대로 그 적)
        foes = [u for u in state.foes(caster) if u.alive]
        pick = next((u for u in foes if u.taunt_turns > 0), None)
        if pick is None and foes:
            pick = state.rng.choice(foes) if len(foes) > 1 else foes[0]   # 적 1명이면 난수를 쓰지 않는다
        state.random_pick = pick
        return [pick] if pick else []
    if t == "random_enemy_same":  # 같은 효과의 앞 절이 고른 그 적
        pick = state.random_pick
        return [pick] if pick is not None and pick.alive else []
    if t == "edge_enemies":     # 욱영: 적군 가장 왼쪽·오른쪽 (슬롯 최소·최대).
        # 좌·우 끝은 별개 타격 인스턴스 — 적이 1명이면 그 적이 좌우끝 둘 다라 2회 맞는다
        # (평타 60+30+30, 궁 140+60+60). 인게임 확인(사용자): 단일 적 2회 타격.
        foes = sorted([u for u in state.foes(caster) if u.alive], key=lambda u: u.slot)
        return [] if not foes else [foes[0], foes[-1]]
    if t == "positions":        # one hit per position; empty -> front enemy (random fallback)
        foes = sorted([u for u in state.foes(caster) if u.alive], key=lambda u: u.slot)
        if not foes:
            return []
        # 조롱(딜집중): 적이 조롱 보유 시 모든 포지션 타격이 그 적에 집중된다
        taunted = next((u for u in foes if u.taunt_turns > 0), None)
        if taunted:
            return [taunted] * len(effect.positions)
        out = []
        for p in effect.positions:
            at = next((u for u in foes if u.slot == p - 1), None)
            out.append(at if at else foes[0])
        return out
    return []


ROLE_KR = {1: "전사", 2: "수호", 3: "치유", 4: "보조", 5: "방해"}
_ROLE_WORD = {"fighter": "전사", "vandal": "방해", "support": "보조", "healer": "치유", "tank": "수호"}
_ELEM_WORD = {"fire": "불속성", "water": "물속성", "wood": "나무속성", "light": "빛속성", "dark": "어둠속성"}


def _who(targets: list, caster: Unit, state: "BattleState", effect: "Effect | None" = None) -> str:
    """Label a log line's recipients by the effect's TARGET FILTER when it has one
    (e.g. '아군 전사', '아군 방해', '아군 전체'), else a single name or count."""
    if not targets:
        return "—"
    tgt = effect.target if effect else ""
    if tgt == "self":
        return "자신"
    if tgt == "allies":
        return "아군 전체"
    if tgt == "adjacent":            # 욱영: 인접 동료 (자신 제외)
        return "인접 동료"
    if tgt == "other_allies":        # 하쿠이: 자신 제외 아군 — 일부만(면역 차단분 등)이면 아래 이름·역할 표기
        others = [a for a in state.team(caster) if a.alive and a is not caster]
        if len(targets) >= len(others):
            return "자신 제외 아군"
    if tgt == "edge_enemies":        # 욱영: 좌우 끝 적
        return "좌우 끝 적"
    if tgt.startswith("allies_"):
        suffix = tgt.split("_", 1)[1]
        word = _ROLE_WORD.get(suffix) or _ELEM_WORD.get(suffix)
        if word:
            return f"아군 {word}"
        if suffix == "lowest_hp":
            return "최저HP 아군"
    if len(targets) == 1:
        return "자신" if targets[0] is caster else targets[0].name
    if all(t.side == "enemy" for t in targets):
        return f"적 {len(targets)}명"
    living = [a for a in state.allies if a.alive]
    if all(t.side == "ally" for t in targets) and len(targets) >= len(living):
        return "아군 전체"
    roles: list[str] = []
    for t in targets:
        r = ROLE_KR.get(t.kind, "")
        if r and r not in roles:
            roles.append(r)
    return f"아군 {'·'.join(roles)}" if roles else f"아군 {len(targets)}명"


def _hp_ok(unit: "Unit | None", op: str, val: float) -> bool:
    """True if the unit's HP% satisfies the gate (op 'lt'/'le'/'eq'/'gt'/'ge', val %).
    No unit -> False."""
    if unit is None or unit.max_hp <= 0:
        return False
    pct = unit.hp / unit.max_hp * 100
    if op == "lt":
        return pct < val
    if op == "le":
        return pct <= val
    if op == "eq":
        return pct == val
    if op == "gt":
        return pct > val
    return pct >= val   # "ge" (기본)


def _target_has(unit: "Unit | None", name: str, count: int = 1) -> bool:
    """대상이 상태 `name`을 보유했는가. '조롱(Taunt)'은 stacks가 아니라 taunt_turns로
    추적되므로 특수 처리 (리카노 '조롱 보유 적 → 주는딜+18%' 등)."""
    if unit is None:
        return False
    if name == "Taunt":
        return unit.taunt_turns > 0
    return unit.stacks.get(name, 0) >= count


def _tcd_active(entry: tuple, target: "Unit | None") -> bool:
    """A conditional-주는딜 entry is live when its stack and/or target-HP gate hold."""
    stack, _bonus, _owner, _skill, hp_op, hp_val, count = entry
    if stack is not None and not _target_has(target, stack, count):
        return False
    if hp_op is not None and not _hp_ok(target, hp_op, hp_val):
        return False
    return True


def _atk_chan_fields(caster: "Unit") -> dict:
    """힐/베리어 ATK 분해용 — 데미지 hit과 동일한 ATK 채널(base × 기초ATK% × ATK% + 고정)."""
    return {"baseLabel": "ATK", "base": caster.base_atk,
            "baseAtk": caster._comp(STAT_BASE_ATK), "atk": caster._comp(STAT_ATK),
            "flat": caster._comp(STAT_ATK_FLAT), "baseTotal": round(caster.atk_eff(), 2)}


def _dot_cast_snapshot(caster: "Unit", tgt: "Unit") -> dict:
    """DoT 부여 시점에 시전자 측 데미지 구성요소를 고정 캡처한다 — 지속딜은 부여 당시
    스펙을 따르고 이후 시전자 ATK/버프 변화엔 영향받지 않는다(대상측 받뎀은 틱 시점 현재값)."""
    dealt = caster._comp(STAT_DMG_DEALT)
    for entry in caster.target_cond_dmg:
        if _tcd_active(entry, tgt):
            stk, bonus, owner, skill, hp_op, hp_val, _count = entry
            cond_kr = kr(stk) if stk else (f"HP<{hp_val:g}%" if hp_op == "lt" else f"HP≥{hp_val:g}%")
            dealt.append({"v": bonus, "by": owner, "skill": skill, "cond": cond_kr})
    return {
        "atk": caster.atk_eff(), "out": caster.outgoing_mult("dot", tgt),
        "base": caster.base_atk, "baseAtk": caster._comp(STAT_BASE_ATK),
        "atkC": caster._comp(STAT_ATK), "flat": caster._comp(STAT_ATK_FLAT),
        "dealt": dealt, "dotDealt": caster._comp(STAT_DOT_DEALT),
        "detail": caster.outgoing_detail("dot", tgt),
    }


# 속성 상성 (인게임 검증: 어둠→빛 ×1.5 = +50%). 순환 불(1)→나무(3)→물(2)→불,
# 빛(4)↔어둠(5) 상호. 키=공격 속성, 값=그 속성이 우위를 점하는 피격 속성.
_ELEM_BEATS = {1: 3, 3: 2, 2: 1, 4: 5, 5: 4}


def _element_mult(atk_el: int, def_el: int) -> float:
    """속성 상성 최종 배수: 상성 ×1.5(+50%) / 역상성 ×0.75(-25%) / 무속성(0)·무관 ×1.0.
    데미지 식 맨 끝(주는딜·받뎀 다 곱한 뒤)에 곱한다(인게임 검증)."""
    if not atk_el or not def_el:
        return 1.0
    if _ELEM_BEATS.get(atk_el) == def_el:
        return 1.5
    if _ELEM_BEATS.get(def_el) == atk_el:
        return 0.75
    return 1.0


def _record_hit(caster: "Unit", tgt: "Unit", pct: float, action: str, act_kr: str,
                src_id: int, src_skill: str, state: "BattleState",
                snap: dict | None = None, base_override: float | None = None,
                base_label: str = "ATK", barrier_comp: list | None = None,
                barrier_pre: float | None = None, barrier_consumed: float = 0.0,
                ex_effect: bool = False) -> None:
    """Compute, apply and log one damage hit. Shared by direct DAMAGE and DoT ticks.
    snap(있으면, DoT): 시전자 측(ATK·주는딜·지속딜증가)을 부여 시점 값으로 고정.
    base_override: ATK 대신 다른 기준값으로 딜(다라완 = 현재 배리어). ATK 채널은 미적용."""
    if snap is not None:                      # DoT: 시전 시점 스냅샷 사용 (시전자 측 고정)
        atk, out = snap["atk"], snap["out"]
        dealt, dot_dealt = list(snap["dealt"]), snap["dotDealt"]
        base, baseAtk, atkC, flat = snap["base"], snap["baseAtk"], snap["atkC"], snap["flat"]
        detail, eff = snap["detail"], []
    elif base_override is not None:           # 배리어 등 비-ATK 기준: ATK 채널(기초ATK%/ATK%/고정) 미적용
        atk = base_override
        out = caster.outgoing_mult(action, tgt)     # 주는딜·발동효과·조롱 대상조건 주는딜 모두 여전히 적용
        dealt = caster._comp(STAT_DMG_DEALT)
        for entry in caster.target_cond_dmg:        # 대상조건 주는딜(리카노 조롱 +18% 등) — out엔 이미 반영, 분해표시에도 추가
            if _tcd_active(entry, tgt):
                stk, bonus, owner, skill, hp_op, hp_val, _count = entry
                cond_kr = kr(stk) if stk else (f"HP<{hp_val:g}%" if hp_op == "lt" else f"HP≥{hp_val:g}%")
                dealt.append({"v": bonus, "by": owner, "skill": skill, "cond": cond_kr})
        dot_dealt = []
        base, baseAtk, atkC, flat = round(base_override, 2), [], [], []
        eff_stat = _ACTION_EFF.get(action, "")
        eff = caster._comp(eff_stat) if eff_stat else []
        detail = caster.outgoing_detail(action, tgt)
    else:
        atk = caster.atk_eff()
        out = caster.outgoing_mult(action, tgt)
        dealt = caster._comp(STAT_DMG_DEALT)
        for entry in caster.target_cond_dmg:
            if _tcd_active(entry, tgt):
                stk, bonus, owner, skill, hp_op, hp_val, _count = entry
                cond_kr = kr(stk) if stk else (f"HP<{hp_val:g}%" if hp_op == "lt" else f"HP≥{hp_val:g}%")
                dealt.append({"v": bonus, "by": owner, "skill": skill, "cond": cond_kr})
        dot_dealt = caster._comp(STAT_DOT_DEALT) if action == "dot" else []
        base, baseAtk = caster.base_atk, caster._comp(STAT_BASE_ATK)
        atkC, flat = caster._comp(STAT_ATK), caster._comp(STAT_ATK_FLAT)
        eff_stat = _ACTION_EFF.get(action, "")
        eff = caster._comp(eff_stat) if eff_stat else []
        if eff_stat == STAT_EX_EFFECT:      # 마타야: 목표물 파세 중첩당 필살기효과 (분해표시)
            for name, per_pct, owner, skill in caster.target_ex_scale:
                n = tgt.stacks.get(name, 0)
                if n:
                    eff.append({"v": round(per_pct * n, 2), "by": owner, "skill": skill,
                                "cond": f"{kr(name)}×{n}"})
        detail = caster.outgoing_detail(action, tgt)
    # '필살기 효과'(리카노 등 아군 필살기효과 증가)를 받는 발동딜에만 ex_effect=True.
    # ※ 다라완 배리어 반격은 이 효과를 받지 않음(사용자 실측 확인) → 호출부에서 ex_effect=False.
    ex_eff = caster._comp(STAT_EX_EFFECT) if ex_effect else []
    if ex_eff:
        out *= 1 + sum(c["v"] for c in ex_eff) / 100
    inc = tgt.incoming_mult(caster.element)
    # 필살기(EX 액션) 피격 한정 받뎀 — 길드 제단 401(보스 필살기 피격 -75%). 별개 곱연산 채널.
    # 트리거 추가딜이 필살기로 판정되는 경우(투명인간 등 action=="ex")도 같이 걸리고, DoT·평타·발동은 제외.
    taken_ex = ([{"v": round(b.value, 2), "by": b.owner, "skill": b.src_skill}
                 for b in tgt.buffs if b.stat == STAT_DMG_TAKEN_EX] if action == "ex" else [])
    if taken_ex:
        inc *= max(0.0, 1 + sum(c["v"] for c in taken_ex) / 100)
    # 발동(트리거 액션) 피격 한정 받뎀 — 길드 제단 시즌 2 426(보스 발동 스킬 피격 -75%). 별개 곱연산 채널.
    # 평타 판정 트리거(이태호 내기혼신 action=="basic")·필살기 판정 트리거(투명인간 action=="ex")·DoT 는 제외.
    taken_trig = ([{"v": round(b.value, 2), "by": b.owner, "skill": b.src_skill}
                   for b in tgt.buffs if b.stat == STAT_DMG_TAKEN_TRIG] if action == "trigger" else [])
    if taken_trig:
        inc *= max(0.0, 1 + sum(c["v"] for c in taken_trig) / 100)
    # 지속(도트) 받는증가는 대상측이라 틱 시점 현재값 (모이루 받는지속딜 +50% 후속 적용 반영)
    dot_taken = ([{"v": round(b.value, 2), "by": b.owner, "skill": b.src_skill}
                  for b in tgt.buffs if b.stat == STAT_DOT_TAKEN] if action == "dot" else [])
    dot_mult = ((1 + sum(c["v"] for c in dot_dealt) / 100) *
                (1 + sum(c["v"] for c in dot_taken) / 100))
    elem = _element_mult(caster.element, tgt.element)   # 속성 상성 (상성×1.5/역상성×0.75/무·무관×1.0)
    if elem > 1.0:   # 제토 만인의 시선(Spotlight≥2): 상성 우위일 때만 상성 추가뎀 보너스에 +x%p 가산.
        ta = caster._sum(STAT_TYPE_ADV_DMG)   # cond_buff라 Spotlight≥2에서만 값이 실린다
        if ta:                                # 상성 +50%에 +30%p → +80% = ×1.8 (인게임 확인, 2026-08-26)
            elem = elem + ta / 100.0
    # 수면(Sleep): 직접 피격만 sleepBonusDamage(+x%)를 받고 각성(효과 해제). DoT 틱(snap)은 수면 무관.
    asleep = snap is None and tgt.stacks.get("Sleep", 0) > 0
    sleep_bonus = tgt.sleep_dmg if asleep else 0.0
    dmg = round(atk * pct / 100 * out * inc * dot_mult * elem * (1 + sleep_bonus / 100), 2)
    tgt.hp -= dmg
    caster.damage_dealt += dmg
    if snap is None:                 # 직접 타격만(DoT 틱 제외) — '적중한 목표물' 판정(need_hit)
        caster.act_hits.append(tgt)
    if asleep:                     # "데미지를 받으면 효과 해제" — 첫 직접피격에 각성(받뎀증·수면 게이트 종료)
        tgt.stacks.pop("Sleep", None)
        tgt.stack_turns.pop("Sleep", None)
        tgt.sleep_dmg = 0.0
    # 받뎀증은 별개 곱연산 채널 2개: 일반(element 0) / 속성(공격자 속성과 일치)
    taken_g = [{"v": round(b.value, 2), "by": b.owner, "skill": b.src_skill}
               for b in tgt.buffs if b.stat == STAT_DMG_TAKEN and b.element == 0]
    taken_p = [{"v": round(b.value, 2), "by": b.owner, "skill": b.src_skill,
                "el": _ELNAME.get(b.element, "")}
               for b in tgt.buffs if b.stat == STAT_DMG_TAKEN
               and b.element != 0 and b.element == caster.element]
    struct = {
        "act": act_kr, "target": tgt.name, "final": dmg,
        "base": base, "atkTotal": round(atk, 2), "baseLabel": base_label,
        "barrierComp": barrier_comp,
        "barrierPre": round(barrier_pre, 2) if barrier_pre is not None else None,
        "barrierConsumed": round(barrier_consumed, 2),
        "baseAtk": baseAtk, "atk": atkC, "flat": flat,
        "skillPct": pct, "skillId": src_id, "skillName": src_skill,
        "dealt": dealt,
        "effLabel": {"basic": "평타뎀", "ex": "EX효과", "trigger": "발동효과", "dot": "지속딜"}.get(action, ""),
        "eff": eff, "effEx": ex_eff,
        "takenG": taken_g, "takenP": taken_p, "takenEx": taken_ex,
        "sleepBonus": round(sleep_bonus, 2),   # 수면 대상 추가 피해 +x%(첫 직접피격 1회)
        "dotDealt": dot_dealt, "dotTaken": dot_taken,
        "elemMult": elem,
    }
    if taken_trig:                   # 걸렸을 때만 싣는다 — 시즌 2 426 이 없는 전투의 로그·골든은 바이트 그대로
        struct["takenTrig"] = taken_trig
    state.record(caster.name,
                 f"{act_kr} → {tgt.name} {dmg:,.2f} = "
                 f"{atk:,.2f}{base_label} × {pct:g}% × {out:.4f}[{detail}] × {inc:.4f}in"
                 + (f" × {elem:g}[{'상성' if elem > 1 else '역상성'}]" if elem != 1.0 else ""),
                 amount=dmg, detail=struct)
    # 흡혈(무명 파4 HP≦30%): 직접 hit(DoT 틱 제외)의 피해 pct%를 자힐. 게이트는 hit마다 현재 HP로 판정
    # → 회복으로 30%를 넘기면 그 다음 hit부터 닫힌다. HEAL 분기와 같은 규칙(받는회복%, max_hp 캡)이되
    # on_heal_received는 쏘지 않는다(자기 흡혈은 '힐 수령' 트리거 대상이 아님).
    if snap is None and dmg > 0 and caster.lifesteal:
        for ls_pct, ls_op, ls_val, ls_owner, ls_skill in caster.lifesteal:
            if ls_op is not None and not _hp_ok(caster, ls_op, ls_val):
                continue
            recv = caster._sum(STAT_HEAL_RECV)
            heal = round(dmg * ls_pct / 100 * max(0.0, 1 + recv / 100), 2)
            if heal <= 0:
                continue
            before = caster.hp
            caster.hp = min(caster.max_hp, caster.hp + heal)
            caster.healing_done += heal
            state.record(caster.name, f"흡혈 → 자신 +{heal:,.0f} (피해의 {ls_pct:g}%, HP {before:,.0f}→{caster.hp:,.0f})",
                         amount=heal, src_id=ls_owner, src_skill=ls_skill,
                         detail={"kind": "heal", "act": "흡혈", "final": heal, "target": caster.name,
                                 "skillPct": ls_pct, "skillId": ls_owner, "skillName": ls_skill,
                                 "healRecv": round(recv, 2), "baseLabel": "피해량", "baseTotal": dmg,
                                 "eff": []})
    if snap is None and dmg > 0:
        _apply_timed_lifesteal(caster, dmg, state)
    if dmg > 0:
        _apply_dmg_taken_flat(tgt, state)


def _apply_timed_lifesteal(caster: "Unit", dmg: float, state: "BattleState") -> None:
    """시한부 흡혈률 버프(STAT_LIFESTEAL — 적월의 코드B 필살·파4가 아군 전체에 부여): 직접 hit(DoT 틱·열상 제외,
    무명 흡혈과 같은 범위)의 피해 × 흡혈률 합 만큼 피해를 준 유닛 자신을 회복한다. 게임은 흡혈을 유닛 속성 하나
    (TBonusProperty.LifeStealRate)로 합산하므로 여러 부여(필살 27% + 파4 20%)는 더한다. 받는 치료량%를 곱하고
    최대 HP에서 멈춘다. 회복 공적은 흡혈을 부여한 동료에게 비율대로 쌓는다(힐·배리어처럼 부여자 몫)."""
    rate = caster._sum(STAT_LIFESTEAL)
    if rate <= 0 or not caster.alive:
        return
    recv = caster._sum(STAT_HEAL_RECV)
    heal = round(dmg * rate / 100 * max(0.0, 1 + recv / 100), 2)
    if heal <= 0:
        return
    before = caster.hp
    caster.hp = min(caster.max_hp, caster.hp + heal)
    comps = caster._comp(STAT_LIFESTEAL)
    team = {getattr(getattr(u, "_kit", None), "char_id", 0): u for u in state.team(caster)}
    for c in comps:
        (team.get(c["by"]) or caster).healing_done += heal * c["v"] / rate
    top = max(comps, key=lambda c: c["v"]) if comps else {"by": 0, "skill": ""}
    state.record(caster.name, f"흡혈 → 자신 +{heal:,.0f} (피해의 {rate:g}%, HP {before:,.0f}→{caster.hp:,.0f})",
                 amount=heal, src_id=top["by"], src_skill=top["skill"],
                 detail={"kind": "heal", "act": "흡혈", "final": heal, "target": caster.name,
                         "skillPct": rate, "skillId": top["by"], "skillName": top["skill"],
                         "healRecv": round(recv, 2), "baseLabel": "피해량", "baseTotal": dmg,
                         "lifesteal": comps, "eff": []})


def _apply_dmg_taken_flat(tgt: "Unit", state: "BattleState") -> None:
    """열상(STAT_DMG_TAKEN_FLAT, 코드B 황혼 연사): 대상이 데미지를 받을 때마다 — 직접 타격·추가타·반격·지속 틱
    1회당 — 부여 시점에 고정된 '부여자 기초 ATK N%'를 고정 데미지로 한 번 더한다(사용자 확인 2026-10-04:
    공격당이 아니라 타격당, 2회 공격이면 2번). 주는딜·받뎀·행동효과·속성 상성 등 어떤 배율도 받지 않고, 딜 공적은
    열상을 건 동료에게 쌓인다. 이 고정 데미지는 _record_hit을 거치지 않아 열상·흡혈·트리거를 다시 일으키지 않는다."""
    for b in [x for x in tgt.buffs if x.stat == STAT_DMG_TAKEN_FLAT and x.value > 0]:
        owner = next((u for u in state.allies if getattr(getattr(u, "_kit", None), "char_id", 0) == b.owner), None)
        dmg = round(b.value, 2)
        tgt.hp -= dmg
        if owner is not None:
            owner.damage_dealt += dmg
        calc = b.calc or {}
        name = b.name or stat_kr(STAT_DMG_TAKEN_FLAT)
        base_eff, pct = calc.get("baseAtkEff", 0.0), calc.get("pct", 0.0)
        # 계산 내역 = 기초 ATK(부여 시점) × N% — 다른 채널은 비어 있다(고정 데미지)
        struct = {
            "act": name, "rider": name, "target": tgt.name, "final": dmg,
            "base": calc.get("base", 0), "atkTotal": base_eff, "baseLabel": "기초ATK",
            "barrierComp": None, "barrierPre": None, "barrierConsumed": 0.0,
            "baseAtk": calc.get("baseAtk", []), "atk": [], "flat": [],
            "skillPct": pct, "skillId": b.owner, "skillName": b.src_skill,
            "dealt": [], "effLabel": "", "eff": [], "effEx": [],
            "takenG": [], "takenP": [], "takenEx": [], "sleepBonus": 0.0,
            "dotDealt": [], "dotTaken": [], "elemMult": 1.0,
        }
        state.record(owner.name if owner is not None else name,
                     f"{name} → {tgt.name} {dmg:,.2f} = {base_eff:,.2f}기초ATK × {pct:g}% (고정 데미지)",
                     amount=dmg, detail=struct, src_id=b.owner, src_skill=b.src_skill)


def apply_effect(effect: Effect, caster: Unit, state: BattleState,
                 current_target: Unit | None, source: str,
                 grantor: Unit | None = None) -> None:
    kind = effect.kind
    if kind == MARKER:
        return
    if kind == ENTER_DEFENSE:            # 다라완 필살: 방어 상태 전환 → 이번 턴 받는 데미지 50% 감소
        caster.defending = True          # (일반 방어와 달리 on_defend 트리거는 발동하지 않음 — 설명 명시)
        state.record(caster.name, "방어 상태 전환 (받는 데미지 50%↓)", amount=0)
        return
    if kind == "UNPARSED":
        state.unapplied[f"미파싱: {effect.raw[:60]}"] += 1
        return
    # 확률 판정 — 트리거는 구독이 발동할 때 굴리지만(_fire_subs), 이벤트 없이 한 줄로 쓰인
    # "N% 확률로 …"(탐랑 수면 40%)은 여기까지 그대로 내려와 **확정 발동**하고 있었다.
    # awaken_with 는 대상마다 따로 굴리므로 제외한다.
    if (kind != TRIGGER and effect.chance < 100 and not effect.awaken_with
            and (state.never_proc
                 or (not state.force_proc and state.rng.random() * 100 >= effect.chance))):
        return
    # 카라트 HP 게이트: 대상 HP%가 임계를 못 넘으면 이 효과(추가타·표지 빌드 등)는 발동 안 함.
    # COND_DMG는 게이트를 저장만 하고 데미지 시점에 평가하므로 여기서 막지 않는다.
    if effect.target_hp_op and kind != COND_DMG \
            and not _hp_ok(current_target, effect.target_hp_op, effect.target_hp_val):
        return

    if kind == TRIGGER:
        cond = effect.condition
        if cond == "on_battle_start":
            for sub in effect.sub_effects:
                apply_effect(sub, caster, state, current_target, source, grantor)
        elif cond == "grant_allies":
            # buddies GAIN the sub-trigger; it buffs the grantor (caster) when it fires.
            # 직접 효과(스택/버프)를 아군 전체에 즉시 부여하는 경우(이태호 오봉만상 등)는
            # 아군 수만큼 "자신 X" 로그가 반복되므로, 첫 아군 로그를 "아군 전체"로 합치고
            # 나머지 아군은 동일 효과라 로그를 생략한다(트리거 설치는 로그가 없어 무영향).
            exclude_self = "Except self" in (effect.raw or "")
            if effect.target == "adjacent":       # 욱영 협동체포: 자신+인접 동료에게만 설치
                recipients = _resolve_targets(effect, caster, state, current_target, grantor)
            else:
                # 생존 필터 없음: 전투불능 아군에게도 설치된다(행동이 없어 발동하지 않음) [assumed: 10301-DEATH-grant-persist]
                recipients = [a for a in state.team(caster)
                              if not (exclude_self and a is caster)]
            for idx, ally in enumerate(recipients):
                before = len(state.log)
                for sub in effect.sub_effects:
                    apply_effect(sub, ally, state, current_target, source, grantor=caster)
                if idx == 0:
                    for ev in state.log[before:]:
                        ev.text = ev.text.replace("자신", "아군 전체", 1)
                else:
                    del state.log[before:]
        elif cond and cond.startswith("enemy_gate:"):
            # enemy-count gate (vs the current dummy count): apply inner only if met
            _, op, n = cond.split(":")
            alive = len([e for e in state.foes(caster) if e.alive])
            if {"ge": alive >= int(n), "le": alive <= int(n), "eq": alive == int(n)}[op]:
                for sub in effect.sub_effects:
                    apply_effect(sub, caster, state, current_target, source, grantor)
        elif cond and cond.startswith("team_elem_gate:"):
            _, elem, n = cond.split(":")
            cnt = sum(1 for a in state.allies if a.alive and a.element == ELEMENT_ID.get(elem, 0))
            if cnt >= int(n):
                for sub in effect.sub_effects:
                    apply_effect(sub, caster, state, current_target, source, grantor)
        elif cond and cond.startswith("team_kind_gate:"):
            # 아군 팀의 <포지션> 캐릭터 수 ≥ N(델라크로이 파5 '수호 포지션 ≧3') — team_elem_gate 와 같은 설치 시점 판정
            _, role, n = cond.split(":")
            cnt = sum(1 for a in state.allies if a.alive and a.kind == CLASS_ID.get(role, 0))
            if cnt >= int(n):
                for sub in effect.sub_effects:
                    apply_effect(sub, caster, state, current_target, source, grantor)
        elif cond == "repeat":
            # fire the body N times = a stack count (own / target / enemies)
            src, _, name = (effect.repeat_stack or "").partition(":")
            if src == "own":
                # 자기 중첩 수 = max(행동 시작 스냅샷, 현재) — 'target' 과 같은 규칙. 같은 행동이 앞서 지운 중첩도
                # 센다(델라크로이 파2: '방화선 제거' 줄이 '중첩 수만큼' 줄보다 앞 — 해석 10448-P1-count-before-remove).
                snap = caster.act_snap or {}
                n = max(snap.get(name, 0), caster.stacks.get(name, 0))
            elif src == "target":
                # count = max(pre-action snapshot, current live). The snapshot ignores a
                # same-action REMOVAL (포르베어 필살이 물보라 제거 후에도 4 카운트); live picks
                # up a same-action ADDITION (임욱잠 평타가 화약 +1 후 그만큼 연발).
                snap = current_target.gate_snap if current_target and current_target.gate_snap is not None else {}
                live = current_target.stacks if current_target else {}
                n = max(snap.get(name, 0), live.get(name, 0))
            else:
                n = sum(u.stacks.get(name, 0) for u in state.enemies)
            for _ in range(n):
                for sub in effect.sub_effects:
                    apply_effect(sub, caster, state, current_target, source, grantor)
        elif cond and cond.endswith(tuple("0123456789")) and effect.stack_name:
            # event-less "When own X ≧ N, ..." gate. A static self-buff becomes a DYNAMIC
            # conditional buff (active whenever X ≥ N — 카라트 호혈표지≥2 → 필살효과+33.75%);
            # other subs keep the fire-once-if-already-met behavior.
            thresh = effect.max_stacks
            met = caster.stacks.get(effect.stack_name, 0) >= thresh
            for sub in effect.sub_effects:
                if sub.kind == BUFF and sub.target == "self" and not sub.condition:
                    entry = (effect.stack_name, sub.stat, sub.magnitude, sub.owner,
                             sub.src_skill, False, thresh)
                    if entry not in caster.cond_buffs:
                        caster.cond_buffs.append(entry)
                elif met:
                    apply_effect(sub, caster, state, current_target, source, grantor)
        else:
            # avoid duplicate registration when the same grant re-fires (e.g. 멍 re-ults
            # at T1 then T4): refresh, don't stack a second identical subscription.
            once = effect.once or any(child.once for child in effect.sub_effects)
            # 시한부 리스너: "for N turns"가 붙은 이벤트-트리거(던컨 방어→평타 추가딜 등)는 N턴 뒤 만료.
            expires = _half_turns(effect.duration) if effect.duration > 0 else -1
            dup = next((s for s in caster.subs if s.event == (cond or "")
                        and s.effects is effect.sub_effects and s.grantor is grantor), None)
            if dup is None:
                caster.subs.append(Subscription(
                    event=cond or "", effects=effect.sub_effects,
                    chance=effect.chance,
                    gate_stack=effect.stack_name, gate_count=effect.max_stacks,
                    param=effect.trigger_param, pos=effect.trigger_pos, grantor=grantor,
                    target_gate_stack=effect.target_stack, target_gate_count=effect.target_count,
                    repeat_stack=effect.repeat_stack, need_team_barrier=effect.team_barrier,
                    need_self_barrier=effect.self_barrier, once=once,
                    consume_gate=effect.consume_gate,
                    self_hp_op=effect.self_hp_op, self_hp_val=effect.self_hp_val,
                    # 제토 도장: '(only once per turn)'가 없는 자기 행동회복 트리거 → 체이닝.
                    # force(100%) 모드에서도 실제 확률(50%)을 굴려 무한 폭발을 막는다.
                    chain_action=any(
                        e.kind == EXTRA_ACTION and e.target == "self"
                        and "once per turn" not in (e.raw or "").lower()
                        for e in effect.sub_effects),
                    expires=expires,
                    installed_action=state.cur_action,
                    per_turn=effect.per_turn, need_hit=effect.need_hit,
                    gate_eq=effect.gate_eq))
            else:
                # 갱신: installed_action 은 최초 설치 값을 유지한다 [assumed: 10301-SYN-10410]
                if once:
                    dup.armed = True        # 재발동(예: 다음 EX) 시 once 보호막 재장전
                if expires > 0:
                    dup.expires = expires   # 재부여(재방어 등) 시 시한부 창 갱신
        return

    targets = _resolve_targets(effect, caster, state, current_target, grantor)
    # effect-level override ("counts as EX Skill damage") wins over the source
    action = effect.force_action or {"fatal": "ex", "ex": "ex", "trigger": "trigger"}.get(source, "basic")
    # display label follows the effective action channel, so force_action="basic"
    # (세엔 "보통공격 시 추가 데미지") shows 평타 and draws 평타뎀, not 발동효과
    act_kr = {"basic": "평타", "ex": "필살", "trigger": "발동"}.get(action, "발동")

    if effect.condition and effect.condition.startswith("while:"):
        # conditional self-buff: active only while the named stack is held (flat)
        req = effect.condition.split(":", 1)[1]
        entry = (req, effect.stat, effect.magnitude, effect.owner, effect.src_skill, False, 1)
        if entry not in caster.cond_buffs:
            caster.cond_buffs.append(entry)
        return

    if effect.condition and effect.condition.startswith("self_hp:"):
        # 자기 HP% 게이트 정적버프(무명 파4 HP≦50% 평타뎀+30% · 몽규 파4 인접 HP≦50% 받뎀-11%):
        # 일반 BUFF로 흘리면 영구·무조건 적용되므로 반드시 여기서 가로채 라이브 조건 목록에 넣는다.
        _, op, hv = effect.condition.split(":")
        entry = (effect.stat, effect.magnitude, op, float(hv), effect.owner, effect.src_skill)
        if entry not in caster.hp_cond_buffs:
            caster.hp_cond_buffs.append(entry)
        return

    if effect.condition and effect.condition.startswith("stack_cap:"):
        name = effect.condition.split(":", 1)[1]      # stack lifetime/cap definition only
        caster.stack_caps[name] = max(caster.stack_caps.get(name, 0), effect.max_stacks)
        return

    if effect.condition and effect.condition.startswith("per_stack:"):
        # named-stack definition: each stack confers `magnitude` of `stat`, capped at
        # max_stacks (열화질보 N중첩 -> 평타뎀 +10%×N). Also fixes the stack's cap so
        # every "+1 stack" op respects it (not the per-op max_stacks=1).
        req = effect.condition.split(":", 1)[1]
        caster.stack_caps[req] = max(caster.stack_caps.get(req, 0), effect.max_stacks)
        if effect.duration > 0:
            # 각 중첩의 고유 수명(골든 열화질보 2턴). 이후 dur=-1 gain도 native>0 경로로 타이머 스택이 됨
            caster.stack_dur[req] = max(caster.stack_dur.get(req, 0), effect.duration)
        entry = (req, effect.stat, effect.magnitude, effect.owner, effect.src_skill, True, 1)
        if entry not in caster.cond_buffs:
            caster.cond_buffs.append(entry)
        return

    if effect.condition and effect.condition.startswith("per_target_stack:"):
        # 마타야 파세: locked target의 이 스택 1중첩당 필살기효과 +magnitude%. 자기 버프가 아니라
        # 데미지 시점 대상 스택 수에 비례 → 별도 채널로 보관하고 outgoing_mult/_record_hit이
        # target.stacks 를 읽어 EX효과 채널에 가산한다 (필살 외 행동엔 EX 채널이 없어 무효).
        req = effect.condition.split(":", 1)[1]
        entry = (req, effect.magnitude, effect.owner, effect.src_skill)
        if entry not in caster.target_ex_scale:
            caster.target_ex_scale.append(entry)
        return

    if effect.condition and effect.condition.startswith("team_elem:"):
        # team-composition gate: ≥N allies of an element -> apply this buff to all
        # allies (else skip). Static vs a dummy, so evaluated once at passive install.
        _, elem, n = effect.condition.split(":")
        elem_id = ELEMENT_ID.get(elem, 0)
        if sum(1 for a in state.allies if a.alive and a.element == elem_id) < int(n):
            return                          # condition not met -> no buff
        # met -> fall through to the BUFF branch (target=allies)

    if kind == TRANSFORM:
        n = caster.stacks.get(effect.stack_name or "", 0)
        if n > 0 and effect.into_stack:
            caster.stacks[effect.into_stack] = caster.stacks.get(effect.into_stack, 0) + n
            caster.stacks[effect.stack_name] = 0
            state.record(caster.name, f"{act_kr} → {kr(effect.stack_name)} → {kr(effect.into_stack)} 전환", amount=0, src_id=effect.owner, src_skill=effect.src_skill)
        return

    if kind == EXTRA_ACTION:
        self_already = caster.extra_granted     # 호출 전 상태 (이태호 2번째 행동 판별용)
        for tgt in targets:
            if tgt is caster:
                # 게임은 턴당 1회 캡을 텍스트로 명시("(only once per turn)", 이태호). 그 표기가
                # 없는 자기 행동회복(제토 도장)은 캡 없이 매 평타 재발동 = 체이닝 → 별도 카운터로
                # 모아 자동 발동한다(외부 grant와 달리 고급 설정 타임라인에 굳히지 않음).
                once = "once per turn" in (effect.raw or "").lower()
                if not once:
                    caster.chain_extra_actions += int(effect.magnitude)
                elif not caster.extra_granted:
                    caster.extra_actions += int(effect.magnitude)
                    caster.extra_granted = True
            elif tgt.turn_acts > 0:            # 임부언 -> P1: 이미 행동을 마친 동료만 회복 효과.
                tgt.extra_actions += int(effect.magnitude)   # 아직 행동 전이면 회복은 낭비(2회 안 됨)
        # self 추가행동이 이번 턴 이미 부여됐으면(이태호 2번째 행동) 재부여 안 되므로 로그 생략
        self_only = bool(targets) and all(t is caster for t in targets)
        if targets and not (self_only and self_already):
            granted = [t for t in targets if t is caster or t.turn_acts > 0]
            tail = "" if granted else " (대상 행동 전 — 회복 무효)"
            state.record(caster.name, f"{act_kr} → {_who(targets, caster, state, effect)} 추가 행동 +{int(effect.magnitude)}{tail}", amount=0, src_id=effect.owner, src_skill=effect.src_skill)
        return

    if kind == COND_DMG:
        tgt_unit = grantor if effect.target == "grantor" else caster
        tgt_unit.target_cond_dmg.append((effect.stack_name, effect.magnitude, effect.owner,
                                         effect.src_skill, effect.target_hp_op, effect.target_hp_val,
                                         max(1, effect.target_count)))   # 마타야 득세: 파세≥3
        return

    if kind == SELF_DAMAGE:
        # 무명 필살 자해: 현재 HP의 N% '실제 데미지' — 배리어·받뎀·방어 배율을 모두 우회해 HP를 직접
        # 깎는다. 이게 HP≦75/50/30% 게이트를 여는 기믹의 핵심이라 흡수시키면 안 됨. 하한 없음(0까지) —
        # 현재HP의 N%라 자해 단독으론 0에 수렴만 하고 도달은 못 하지만, 인위적 1하한을 두지 않아 저체력을
        # 더 밀어넣고 턴/피격 피해와 겹치면 죽을 수 있게 한다(0이면 전투불능).
        before = caster.hp
        dmg = round(before * effect.magnitude / 100, 2)
        caster.hp = max(0.0 if state.allow_death else 1.0, before - dmg)
        hp_pct = round(caster.hp / caster.max_hp * 100, 1) if caster.max_hp else 0.0
        state.record(caster.name,
                     f"{act_kr} → 자신 실제 데미지 {dmg:,.0f} (현재HP {effect.magnitude:g}% · HP {before:,.0f}→{caster.hp:,.0f}, {hp_pct:g}%)",
                     amount=0, src_id=effect.owner, src_skill=effect.src_skill,
                     detail={"kind": "selfdmg", "dmg": dmg, "pct": effect.magnitude,   # kind 지정 → 차트 데미지 집계 제외
                             "hpBefore": round(before, 2), "hpAfter": round(caster.hp, 2), "hpPct": hp_pct})
        _die_if_dead(caster, state)
        return

    if kind == LIFESTEAL:
        # 무명 파4 흡혈: 등록만 — 실제 회복은 _record_hit이 직접 hit마다 dmg×pct%로 처리(HP 게이트 라이브).
        entry = (effect.magnitude, effect.self_hp_op, effect.self_hp_val, effect.owner, effect.src_skill)
        if entry not in caster.lifesteal:
            caster.lifesteal.append(entry)
        return

    if kind == REVIVE:
        # 기리안 도장: 사망한 랜덤 아군 1명을 최대HP N%로 부활. 확률(on_ex X%)은 감싸는 구독이 이미
        # 게이트했으므로 여기선 무조건 실행. 사망자가 없으면 불발(로그만).
        dead = [u for u in state.team(caster) if not u.alive and not u.is_dummy]
        if not dead:
            state.record(caster.name, f"{act_kr} → 부활 불발 (전투불능 아군 없음)", amount=0,
                         src_id=effect.owner, src_skill=effect.src_skill,
                         detail={"kind": "revive", "noTarget": True})
            return
        tgt = state.rng.choice(dead)
        tgt.revive(effect.magnitude)
        state.record(tgt.name, f"부활 — {caster.name}이(가) 되살림 (HP {effect.magnitude:g}% 로 복귀)",
                     amount=0, src_id=effect.owner, src_skill=effect.src_skill,
                     detail={"kind": "revive", "hpPct": effect.magnitude, "hp": round(tgt.hp, 2), "by": effect.owner})
        return

    if kind == DAMAGE:
        if effect.each_turn and effect.duration > 0:
            # 지속딜(DoT): 매 턴 _tick_dots 가 같은 공식으로 한 번씩 적용한다 (지속 채널 = 평타뎀/EX효과
            # 안 받고 주는딜·받뎀만). 부여 시점엔 등록만. 같은 스킬의 DoT는 갱신(인스턴스 1개),
            # 다른 스킬의 DoT는 공존한다 (모이루 평타↔방어 도트, 최유희 도트 등 — 각각 별개 스킬).
            # 같은 스킬·같은 배율이라도 **다른 줄**(설명문의 다른 줄)이면 공존한다(해석 10447-SIG-two-dots) — 말폰 도장 패시브의
            # '피사체 선정≧3'·'초점 맞추기≧3' 두 줄(각 18%·3턴). 같은 줄 재적용만 갱신(버프의 줄 단위 dedup 과 같은 규칙).
            for tgt in targets:
                snap = _dot_cast_snapshot(caster, tgt)   # 부여 시점 시전자 스펙 고정
                # 같은 스킬의 서로 다른 도트 라인(최유희 궁: 단일 50% + 전체 25%)은 공존해야 하므로
                # 마그니튜드도 키에 포함 — 같은 (스킬, 배율) 재적용만 갱신, 다른 배율은 별개 도트.
                same = next((e for e in caster.dots if e[0] is tgt
                             and e[3] == effect.owner and e[4] == effect.src_skill
                             and e[1] == effect.magnitude and e[6] == id(effect)), None)
                if same:
                    same[1] = effect.magnitude          # 같은 스킬 재적용 -> 턴·스냅샷 갱신
                    same[2] = int(effect.duration)
                    same[5] = snap
                else:
                    caster.dots.append([tgt, effect.magnitude, int(effect.duration),
                                        effect.owner, effect.src_skill, snap, id(effect)])
                state.record(caster.name,
                             f"{act_kr} 지속딜 → {tgt.name} {effect.magnitude:g}%/턴 ×{effect.duration}턴",
                             amount=0, src_id=effect.owner, src_skill=effect.src_skill)
            return
        bo = caster.barrier if effect.of_barrier else None      # 다라완: 현재 배리어 수치 기준
        bl = "배리어" if effect.of_barrier else "ATK"
        comp = None
        if effect.of_barrier:
            # ★ 구성 = 실제 배리어 인스턴스 각각을 그대로 (합산·재계산 X). 같은 스킬(파도 차징)이라도
            #   방어한 아군마다 그 아군 ATK로 개별 계산된 값이므로, 저장된 생성계산식/현재값을 그대로 가져온다.
            comp = [{"src": b[2], "v": round(b[0], 2),
                     "orig": round((b[3] or {}).get("final", b[0]), 2), "detail": b[3],
                     "turn": (b[3] or {}).get("turn"), "actId": (b[3] or {}).get("actId")}
                    for b in caster.barriers if b[0] > 0]
        # 피격으로 배리어가 소모됐으면 반격 기준값을 "기존 배리어 − 소모"로 표시
        bpre = caster.barrier_pre_hit if effect.of_barrier else None
        bcons = caster.barrier_absorbed if (effect.of_barrier and bpre is not None) else 0.0
        for tgt in targets:
            _record_hit(caster, tgt, effect.magnitude, action, act_kr,
                        effect.owner, effect.src_skill, state, base_override=bo,
                        base_label=bl, barrier_comp=comp, barrier_pre=bpre, barrier_consumed=bcons,
                        ex_effect=False)   # 배리어 반격은 리카노 등 아군 필살기효과 증가를 받지 않음(사용자 실측 확인)
    elif kind in (BUFF, DEBUFF):
        if effect.condition == "remove_stat_buff":
            # 세숭 궁: 방어로 얻은 '주는딜 +15%(최대 2중첩)' 버프를 소모. named 스택이 아니라 Buff라
            # stat+owner로 매칭해 자기 것만 제거(팀원이 준 같은 stat 버프는 owner가 달라 보존).
            for tgt in targets:
                before = len(tgt.buffs)
                tgt.buffs = [b for b in tgt.buffs
                             if not (b.stat == effect.stat and b.owner == effect.owner)]
                if len(tgt.buffs) < before:
                    state.record(caster.name,
                                 f"{act_kr} → {tgt.name} {effect.stat} 자기버프 제거",
                                 src_id=effect.owner, src_skill=effect.src_skill)
            return
        flat_calc = None
        if effect.stat == STAT_DMG_TAKEN_FLAT:
            # 열상: 부여 시점 기초 ATK(기초ATK% 포함, ATK% 제외)로 값을 고정한다 — 이후 시전자 버프 변화와 무관
            flat_calc = {"base": caster.base_atk, "baseAtk": caster._comp(STAT_BASE_ATK),
                         "baseAtkEff": round(caster.base_atk_eff(), 2), "pct": effect.magnitude}
        for tgt in targets:
            if flat_calc is not None:
                stat = STAT_DMG_TAKEN_FLAT
                val = round(effect.magnitude / 100 * caster.base_atk_eff(), 2)
            elif effect.of_base_atk:
                # "+X% of own base ATK": base ATK includes the caster's base-ATK%
                # buffs (not regular ATK% buffs), snapshotted at grant time
                stat = STAT_ATK_FLAT
                val = effect.magnitude / 100 * caster.base_atk_eff()
            else:
                stat, val = (effect.stat or "?"), effect.magnitude
            # dedup by effect-OBJECT identity: the SAME skill line re-applied
            # refreshes; DIFFERENT lines coexist even when text/value is
            # identical (defend +30% base-ATK vs fatal +30% base-ATK are
            # separate skills -> both apply). Only "up to N stacks" effects
            # stack to N copies.
            ekey = id(effect)
            same = [b for b in tgt.buffs if b.key == ekey]
            if same and len(same) >= max(1, effect.max_stacks):
                # 캡 도달: '가장 오래된 1개'만 갱신(replace-oldest)해 각 중첩의 개별 3턴 타이머를
                # 유지한다. 예전엔 재적용마다 10중첩 '전부'를 갱신해서, 지속시간 안에 다시 부여되면
                # 스택이 영구 고정됐다(크로크라인 변환 버프가 현재 스택 수와 무관하게 dmg_dealt
                # 20%로 못 빠지던 버그). 영구버프(turns<0)·max_stacks=1은 거동이 그대로다.
                oldest = min(same, key=lambda b: (b.turns if b.turns >= 0 else 1 << 30))
                oldest.value = val                           # update to new snapshot
                oldest.turns = _half_turns(effect.duration)  # renew only the oldest stack
            else:
                tgt.buffs.append(Buff(stat, val, _half_turns(effect.duration),
                                      src=source, key=ekey, element=effect.element,
                                      owner=effect.owner, src_skill=effect.src_skill))
            if flat_calc is not None:               # 열상: 재부여(갱신)도 새 스냅샷 계산식으로
                for b in tgt.buffs:
                    if b.key == ekey:
                        b.name, b.calc = kr(effect.stack_name), flat_calc
            if stat == STAT_DMG_TAKEN_BIG:          # 큰 피격 받뎀: 문턱(자신 최대 HP %)을 버프에 싣는다
                for b in tgt.buffs:
                    if b.key == ekey:
                        b.calc = {"overPct": effect.big_hit_pct}
            # 오렘 파1(eff 6002, "Barrier granted by self +X%"): '받는 배리어 +X%' 버프를 두는 순간,
            # 부여 시점에 이 보너스를 아직 못 받은(barRecv≤0) 자기 보유 배리어에만 +X%를 1회 소급.
            # barRecv 태그로 (a)이미 소급된 배리어 재소급 (b)부여 시점 recv와의 이중적용 을 모두 방지
            # → 매 평타 복리 없음. (다라완 eff8003은 barrier_self_amp=False라 소급 안 함.)
            if effect.barrier_self_amp:
                amped = 0
                for b in tgt.barriers:
                    st = b[3] if len(b) > 3 and isinstance(b[3], dict) else None
                    if st is not None and st.get("barRecv", 0) <= 0:
                        b[0] = round(b[0] * (1 + effect.magnitude / 100), 2)
                        st["barRecv"] = effect.magnitude
                        st["final"] = b[0]
                        amped += 1
                if amped:
                    state.record(caster.name,
                                 f"{act_kr} → {tgt.name} 기존 배리어 소급 +{effect.magnitude:g}%",
                                 amount=0, src_id=effect.owner, src_skill=effect.src_skill)
        if source != "passive" and targets:           # show buff/debuff actions in the log
            atk_calc = None
            if flat_calc is not None:
                vl = f"{kr(effect.stack_name)} +{val:,.0f} 고정 데미지"
                atk_calc = {"calc": "flatAtk", "base": flat_calc["base"], "baseAtk": flat_calc["baseAtk"],
                            "pct": effect.magnitude, "val": round(val, 2)}
            elif effect.of_base_atk or stat == STAT_ATK_FLAT:
                vl = f"고정ATK {val:+,.0f}"
                if effect.of_base_atk:                 # 고정ATK = base × (1+기초ATK%) × 부여%
                    atk_calc = {"calc": "flatAtk", "base": caster.base_atk,
                                "baseAtk": caster._comp(STAT_BASE_ATK),
                                "pct": effect.magnitude, "val": round(val, 2)}
            else:
                el = ({1: "불 ", 2: "물 ", 3: "나무 ", 4: "빛 ", 5: "어둠 "}.get(effect.element, "")
                      if stat == STAT_DMG_TAKEN else "")
                vl = f"{el}{stat_kr(stat)} {effect.magnitude:+g}%"
            dur = f" {effect.duration}턴" if effect.duration > 0 else ""
            kind_kr = "디버프" if kind == DEBUFF else "버프"
            state.record(caster.name, f"{act_kr} {kind_kr} → {_who(targets, caster, state, effect)} {vl}{dur}",
                         amount=0, detail=atk_calc, src_id=effect.owner, src_skill=effect.src_skill)
    elif kind == STACK:
        # "awaken X or Y" -> each status rolls independently at the effect's chance
        names = _split_stack_names(effect.stack_name or "?")   # "A, B, and C" -> 개별 스택(크로크라인)
        if effect.awaken_with:
            names.append(effect.awaken_with)
        fired: list[str] = []            # names that actually activated (independent rolls)
        switch_from = (effect.condition[len(SWITCH_COND):].split("|")
                       if effect.condition and effect.condition.startswith(SWITCH_COND) else None)
        for tgt in targets:
            for old in switch_from or ():    # 'Switch to X'(코드XY): 같은 스킬의 다른 전환 상태를 먼저 지운다
                if old:
                    tgt.stacks[old] = 0
                    tgt.stack_turns.pop(old, None)
            for name in names:
                if effect.awaken_with and effect.chance < 100 \
                        and (state.never_proc
                             or (not state.force_proc and state.rng.random() * 100 >= effect.chance)):
                    continue
                if name not in fired:
                    fired.append(name)
                if effect.magnitude <= -9000:    # "remove X from self" -> clear all
                    tgt.stacks[name] = 0
                    tgt.stack_turns.pop(name, None)
                    continue
                cur = tgt.stacks.get(name, 0)
                delta = int(effect.magnitude) if effect.magnitude else 1
                # any op that DEFINES a cap (max_stacks>1, e.g. 물보라 '최대 4중첩')
                # registers it, so later bare "+1 stack" ops (max_stacks=1) don't clamp
                # the stack back down to 1 (열화질보·물보라).
                if effect.max_stacks > 1:
                    tgt.stack_caps[name] = max(tgt.stack_caps.get(name, 0), effect.max_stacks)
                cap = max(tgt.stack_caps.get(name, 0), effect.max_stacks, 1)
                if effect.duration > 0:
                    tgt.stack_dur[name] = effect.duration   # 이 스택의 고유 수명 기억
                native = tgt.stack_dur.get(name, 0)
                # 타이머 스택: 한 번이라도 duration>0로 정의된 스택은, 이후 dur=0인 ±조작(상어수탄 평타 -1/+1
                # 등)에도 타이머 리스트를 유지한다. (혼합형 스택이 영구로 변질돼 변환 시 리셋되던 버그 수정)
                if effect.duration > 0 or native > 0:
                    # 중첩마다 개별 수명. 재적용해도 기존 중첩의 남은 시간은 유지되고 각자 만료(전체 리셋 X).
                    timers = list(tgt.stack_turns[name]) if isinstance(tgt.stack_turns.get(name), list) else []
                    if delta > 0:
                        timers.extend([_half_turns(effect.duration if effect.duration > 0 else native)] * delta)
                        if len(timers) > cap:
                            timers = timers[len(timers) - cap:]   # 초과분은 가장 오래된 것부터 밀어냄
                    elif delta < 0:
                        timers = timers[:max(0, len(timers) + delta)]
                    tgt.stack_turns[name] = timers
                    tgt.stacks[name] = len(timers)
                else:                                  # 영구 상태 스택 (각흔·화약 등) — 카운트 직접 관리
                    tgt.stacks[name] = max(0, min(cur + delta, cap))
                    tgt.stack_turns[name] = -1
        if source != "passive" and targets and fired:
            who = _who(targets, caster, state, effect)
            amt = ("제거" if effect.magnitude <= -9000 else "전환" if switch_from is not None
                   else f"{(int(effect.magnitude) or 1):+d}중첩")
            # awaken (흑구/백구 등) = 각각 독립 확률 → 활성화된 것만 따로 한 줄씩
            labels = ([kr(n, effect.owner) for n in fired] if effect.awaken_with
                      else ["·".join(kr(n, effect.owner) for n in fired)])
            for label in labels:
                state.record(caster.name, f"{act_kr} → {who} {label} {amt}",
                             amount=0, src_id=effect.owner, src_skill=effect.src_skill)
    elif kind == CD_MOD:
        applied, blocked = [], []           # blocked = 시한부 CD 변동 면역(cd_immune_turns)으로 무효된 대상
        for tgt in targets:
            # 시한부 CD 변동 면역(임부언 필살): 출처(자기·아군·제단) 무관하게 모든 CD 변동을 무효화
            if tgt.cd_immune_turns != 0:
                blocked.append(tgt)
                continue
            applied.append(tgt)             # 제토 차단분도 종전처럼 로그 대상에 남긴다(로그 불변)
            # 제토: CD 불변 유닛은 '외부' 소스의 CD 조작을 무시. 자기 자신의 CD_MOD
            # (passive1 1턴 -30)은 owner==자기 char_id 이므로 허용.
            if getattr(tgt, "cd_immune", False) and effect.owner != getattr(getattr(tgt, "_kit", None), "char_id", 0):
                continue
            tgt.cd_remaining = max(0, tgt.cd_remaining + int(effect.magnitude))
            # 확정 쿨: 확률 트리거(제단 1012·1013)·효과 자체 확률이 붙은 변동은 넣지 않는다(플래너·프로브의 보장 CD).
            if not getattr(effect, "_prob_cd", False) and effect.chance >= 100:
                tgt.cd_sure = max(0, tgt.cd_sure + int(effect.magnitude))
                # 다른 동료 스킬의 확정 감소(하쿠이 '자신 제외 아군 −1'·하쿠이 편성의 임부언 −3) — 자기 효과·제단(ALTAR_OWNER)은 제외
                if effect.magnitude < 0 and state.team_cut and any(
                        u is not tgt and getattr(getattr(u, "_kit", None), "char_id", None) == effect.owner
                        for u in state.allies):
                    tgt.cd_ext_pull = True
        if applied:
            state.record(caster.name, f"{act_kr} → {_who(applied, caster, state, effect)} 필살 CD {int(effect.magnitude):+d}", amount=0, src_id=effect.owner, src_skill=effect.src_skill)
        if blocked:
            state.record(caster.name, f"{act_kr} → {_who(blocked, caster, state, effect)} 필살 CD {int(effect.magnitude):+d} "
                         f"(CD 변동 면역으로 무효)", amount=0, src_id=effect.owner, src_skill=effect.src_skill)
    elif kind == CD_IMMUNE:
        # 시한부 CD 변동 면역 부여/갱신(임부언 필살 → 포지션1 동료). 같은 필살의 CD 감소는 효과 순서상 먼저 적용된다.
        # 이미 면역 중이면 남은 기간과 새 기간 중 긴 쪽으로 갱신(중첩 X). duration≤0(기간 없음)=전투 내 영구(-1).
        ht = _half_turns(effect.duration) if effect.duration > 0 else -1
        for tgt in targets:
            if ht < 0 or tgt.cd_immune_turns < 0:
                tgt.cd_immune_turns = -1
            else:
                tgt.cd_immune_turns = max(tgt.cd_immune_turns, ht)
        if targets:
            span = f"{effect.duration}턴" if effect.duration > 0 else "영구"
            state.record(caster.name, f"{act_kr} → {_who(targets, caster, state, effect)} CD 변동 면역({span})",
                         amount=0, src_id=effect.owner, src_skill=effect.src_skill)
    elif kind == HEAL:
        atk = caster.atk_eff()
        mult = caster.support_mult(action)
        detail = caster.support_detail(action)
        eff_stat = _ACTION_EFF.get(action, "")
        # '치료를 받을 때' 트리거(on_heal_received — 다라완 파4·몽규 파2·델라크로이 파4, 원본 eff20005)는 행동 본문의
        # 치료 진행(평타·필살기 판정)에만 반응하고, 발동 효과로 들어온 치료('…치료 진행' 발동)에는 반응하지 않는다
        # (피드백 행 35). 지속 치료의 틱은 HOT_TICK_FIRES_HEAL_RECEIVED 를 따른다(피드백 행 36, _tick_hots).
        heal_trigger = action != "trigger"
        for tgt in targets:
            # of_max_hp면 대상 최대HP의 X%(시전자 ATK 무관), 아니면 ATK% × 효과배율
            if effect.of_max_hp:
                raw = tgt.max_hp_eff() * effect.magnitude / 100
                basef = {"baseLabel": f"{tgt.name} 최대HP", "baseTotal": round(tgt.max_hp_eff(), 2)}
            else:
                raw = atk * effect.magnitude / 100 * mult
                basef = _atk_chan_fields(caster)       # base × 기초ATK% × ATK% + 고정 풀분해
            recv = tgt._sum(STAT_HEAL_RECV)                  # 받는 회복량 증가
            # 0 하한: 길드 제단 별 1·2층 "받는 치료 -75%"가 합산되면 -150% — 음수 힐(피해)이 되지 않게
            per = round(raw * max(0.0, 1 + recv / 100), 2)
            struct = {
                "kind": "heal", "act": act_kr, "final": per, "target": tgt.name,
                "skillPct": effect.magnitude, "skillId": effect.owner, "skillName": effect.src_skill,
                "eff": caster._comp(eff_stat) if (eff_stat and not effect.of_max_hp) else [],
                "healRecv": round(recv, 2), **basef,
            }
            # 로그 텍스트는 버프 라인처럼 간결하게, 계산식은 detail(드릴다운)에
            if effect.duration and effect.duration > 0:     # heal-over-time
                # 같은 스킬·대상의 지속힐 재적용은 갱신(중첩 X) — DoT와 동일. 맹씨 취심신왕처럼
                # 매 평타로 재설치되는 HoT가 인스턴스 누적되던 버그 수정.
                same = next((h for h in caster.hots if len(h) > 3 and h[0] is tgt
                             and h[3].get("skillId") == effect.owner
                             and h[3].get("skillName") == effect.src_skill
                             and h[3].get("skillPct") == effect.magnitude), None)
                if same:
                    same[1:] = [per, effect.duration, struct, heal_trigger]
                else:
                    caster.hots.append([tgt, per, effect.duration, struct, heal_trigger])
                state.record(caster.name,
                             f"{act_kr} 지속힐 → {tgt.name} +{per:,.0f}/턴 ({effect.duration}턴)",
                             src_id=effect.owner, src_skill=effect.src_skill,
                             detail={**struct, "hot": effect.duration})
            else:
                tgt.hp = min(tgt.max_hp, tgt.hp + per)
                caster.healing_done += per
                state.record(caster.name, f"{act_kr} 힐 → {tgt.name} +{per:,.0f}",
                             amount=per, src_id=effect.owner, src_skill=effect.src_skill, detail=struct)
                if heal_trigger:
                    _fire_subs(tgt, "on_heal_received", state, caster)   # 힐 수령 트리거(다라완 파4: 받는 배리어 +24%)
    elif kind == BARRIER:
        # 베리어 기준값: of_max_hp면 최대HP%(HP버프 반영), 아니면 ATK% (오렘·다라완파4 = 최대HP의 X%)
        base = caster.max_hp_eff() if effect.of_max_hp else caster.atk_eff()
        base_lbl = "최대HP" if effect.of_max_hp else "ATK"
        # 배리어는 '그것을 부여한 행동'의 효과 채널로만 증폭된다(힐과 동일 규칙, support_mult):
        #   평타 배리어 → 평타뎀(멍 패시브 등) / 필살 배리어 → EX효과(오렘·쿠모야마) /
        #   트리거 배리어 → 발동효과(다라완 파2·모이루). 이전엔 부여 방식과 무관하게 발동효과를
        #   하드코딩해서 오렘·쿠모야마의 필살 배리어가 발동효과를 잘못 받았다(사용자 실측: 오렘
        #   쉴드는 발동효과 버프에 반응하지 않음). "베리어=발동효과"는 트리거 배리어에만 맞는 규칙.
        eff_stat = _ACTION_EFF.get(action, "")
        eff_comps = caster._comp(eff_stat) if eff_stat else []
        mult = caster.support_mult(action)
        amt = round(base * effect.magnitude / 100 * mult, 2)
        # 드릴다운: ATK 기반은 base×기초ATK%×ATK%+고정 풀분해, HP 기반은 정적 최대HP
        basef = {"baseLabel": "최대HP", "baseTotal": round(caster.max_hp_eff(), 2)} if effect.of_max_hp \
            else _atk_chan_fields(caster)
        struct = {
            "kind": "barrier", "act": act_kr, "final": round(amt, 2),
            "skillPct": effect.magnitude, "skillId": effect.owner, "skillName": effect.src_skill,
            "eff": eff_comps,   # 부여 행동에 맞는 효과 채널(평타뎀/EX효과/발동효과)
            "effLabel": {"basic": "평타뎀", "ex": "EX효과", "trigger": "발동효과"}.get(action, "효과"),
            **basef,
        }
        dur = f" ({effect.duration}턴)" if effect.duration and effect.duration > 0 else ""
        bt = _half_turns(effect.duration) if effect.duration and effect.duration > 0 else -1
        bsrc = effect.src_skill or act_kr    # 배리어 출처(스킬명) — 추적/구성 로그용
        for tgt in targets:
            # 수령자측 배리어 증폭(다라완 파4: 힐 받으면 이후 얻는 배리어 +24%) — 부여 시점 값으로 곱연산
            recv = tgt._sum(STAT_BAR_RECV)
            amt_t = round(amt * (1 + recv / 100), 2) if recv else amt
            bar_recv_comp = [{"v": round(b.value, 2), "by": b.owner, "skill": b.src_skill}
                             for b in tgt.buffs if b.stat == STAT_BAR_RECV]   # 클릭 시 출처 스킬용
            tstruct = {**struct, "final": amt_t, "barRecv": round(recv, 2), "barRecvComp": bar_recv_comp,
                       "turn": state.turn, "actId": state.cur_action}
            # [금액, 타이머, 출처, 생성계산식(+생성 턴/액션ID)] — 재귀 드릴다운 + "추적" 점프용
            tgt.barriers.append([amt_t, bt, bsrc, tstruct])
            caster.barrier_done += amt_t
            state.record(caster.name, f"{act_kr} 베리어 → {tgt.name} +{amt_t:,.0f}{dur}",
                         amount=amt_t, src_id=effect.owner, src_skill=effect.src_skill,
                         detail={**tstruct, "target": tgt.name})
    elif kind == CC:
        if effect.stat == "taunt":     # 조롱: 이 유닛(들)이 상대편의 공격을 강제로 끌어온다
            for tgt in targets:
                # 조롱은 명시 지속시간만큼만(게임 정확: 1턴). 이전엔 적-조롱에 +1해 다음 아군 턴까지
                # 끌었으나, 1턴 조롱이 2턴처럼 작동해 조롱 게이트 효과(리카노 빛나는스타 +18% 주는딜,
                # 딜집중)가 다음 턴까지 잘못 적용됐다. 행동 순서는 우선순위로 조절.
                if tgt.taunt_turns <= 0:            # 새로 조롱 획득 → 건 시점 기록(연속 유지 중이면 최초 시점 보존)
                    tgt.taunt_since = state.cur_action
                tgt.taunt_turns = max(tgt.taunt_turns, max(1, effect.duration))
            if targets:
                state.record(caster.name, f"{act_kr} → {_who(targets, caster, state, effect)} 조롱 {effect.duration}턴",
                             amount=0, src_id=effect.owner, src_skill=effect.src_skill)
        elif effect.stat == "untaunt":   # 조롱 해제(마타야 반격 자세 종료 시 함께 꺼짐)
            for tgt in targets:
                if tgt.taunt_turns > 0:
                    tgt.taunt_turns = 0
                    tgt.taunt_since = 0
                    state.record(caster.name, f"{act_kr} → {tgt.name} 조롱 해제",
                                 amount=0, src_id=effect.owner, src_skill=effect.src_skill)
        elif effect.stat == "sleep":   # 수면(탐랑): Sleep 상태 + 받뎀 +x%. 첫 직접피격에 각성(_record_hit에서 소비)
            for tgt in targets:
                tgt.stacks["Sleep"] = 1
                tgt.stack_turns["Sleep"] = _half_turns(effect.duration)
                tgt.sleep_dmg = effect.magnitude
            if targets:
                extra = f" (받뎀 +{effect.magnitude:g}%)" if effect.magnitude else ""
                state.record(caster.name,
                             f"{act_kr} → {_who(targets, caster, state, effect)} 수면 {effect.duration}턴{extra}",
                             amount=0, src_id=effect.owner, src_skill=effect.src_skill)
        else:
            # other crowd-control (기절/마비 등): not damage-relevant in dummy mode
            state.unapplied[f"미모델링({kind})"] += 1


def _team_has_barrier(caster: Unit, state: BattleState) -> bool:
    """True if every living ally currently holds a barrier (오렘 충격역류 발동 조건).
    Any source's barrier counts — 기리안 방어 쉴드 등 포함."""
    return all(u.barrier > 0 for u in state.team(caster) if u.alive)


def _is_poisoned(tgt: "Unit | None", state: BattleState) -> bool:
    """대상이 중독(지속 데미지/DoT)을 보유했는가 — 누군가 이 대상에게 건 DoT가 있으면 True (최유희)."""
    if tgt is None:
        return False
    return any(e[0] is tgt for u in state.allies + state.enemies for e in u.dots)


def _prob_cd_amount(effects: list, owner: Unit) -> int:
    """이 트리거가 '확률로 자기 필살 CD를 줄이는 효과만' 담고 있으면 그 감소량(양수), 아니면 0.
    제단 1012·1013 같은 효과를 ID 가 아니라 모양(자기 대상 CD_MOD 음수)으로 판별한다 — 새 제단·캐릭터에도 그대로.
    외부 CD 조작을 막는 유닛(cd_immune)은 남이 준 감소가 안 걸리므로 그 몫은 0."""
    if not effects:
        return 0
    total = 0
    own = getattr(getattr(owner, "_kit", None), "char_id", 0)
    for eff in effects:
        if eff.kind != CD_MOD or eff.target != "self" or eff.magnitude >= 0:
            return 0
        if owner.cd_immune and eff.owner != own:
            continue
        total += int(-eff.magnitude)
    return total


def _sub_misses(sub: Subscription, owner: Unit, state: BattleState) -> bool:
    """확률 트리거가 이번에 '안 터지는가'. 확률 쿨 감소를 계획에 맞춰 성공으로 보는 유닛(cd_assist)은
    확률 CD 감소를 굴리지 않고 기회로 적립한다(실제 감소는 계획한 궁에서 필요한 만큼만 — _consume_cd_assist)."""
    if sub.chance >= 100:
        return False
    if owner.cd_assist:
        amt = _prob_cd_amount(sub.effects, owner)
        if amt and owner.cd_immune_turns != 0:
            # 시한부 CD 변동 면역 중: 확률 CD 감소는 성공으로 가정하더라도 무효 → 적립하지 않고 무효로 기록
            src = sub.effects[0] if sub.effects else None
            state.record(owner.name, f"발동 → 자신 필살 CD -{amt} (CD 변동 면역으로 무효 · 성공 가정 적립 안 함)",
                         amount=0, src_id=getattr(src, "owner", 0), src_skill=getattr(src, "src_skill", ""))
            return True
        if amt:
            owner.cd_bank += amt
            owner.cd_opps.append((float(sub.chance), amt))
            return True
    return state.never_proc or ((not state.force_proc or sub.chain_action)
                                and state.rng.random() * 100 >= sub.chance)


def _turn_ok(sub: Subscription, state: BattleState) -> bool:
    """턴당 1회 구독(per_turn)이 이번 턴 아직 발동하지 않았는가."""
    return not sub.per_turn or sub.fired_turn != state.turn


def _ult_ready(unit: Unit) -> bool:
    """계획·연동이 궁을 요구할 때의 준비 판정 — 실제 쿨이 찼거나, 확률 쿨 감소 가정(cd_assist)으로 채울 수 있다."""
    return unit.cd_remaining <= 0 or (unit.cd_assist and unit.cd_remaining <= unit.cd_bank)


def _assist_prob(opps: list, need: int) -> float:
    """기회 [(확률%, 감소량)] 중 성공한 감소량 합이 need 이상일 확률."""
    dist = {0: 1.0}
    for chance, amt in opps:
        p = chance / 100.0
        nxt: dict[int, float] = {}
        for s, pr in dist.items():
            hit = min(need, s + amt)
            nxt[hit] = nxt.get(hit, 0.0) + pr * p
            nxt[s] = nxt.get(s, 0.0) + pr * (1 - p)
        dist = nxt
    return dist.get(need, 0.0)


def _consume_cd_assist(unit: Unit, state: BattleState) -> None:
    """남은 쿨을 적립된 확률 감소로 채워 지금 궁을 쓸 수 있게 한다(필요한 만큼만 성공한 것으로 본다)."""
    need = unit.cd_remaining
    if need <= 0:
        return
    unit.cd_assist_prob *= _assist_prob(unit.cd_opps, need)
    unit.cd_assist_uses += 1
    unit.cd_remaining = 0
    state.record(unit.name, f"확률 쿨 감소 성공 가정 → 필살 CD -{need}", amount=0)


def _ready_subs(caster: Unit, event: str, state: BattleState,
                current_target: Unit | None) -> list[tuple[Subscription, str]]:
    """Subs that fire for `event` now: gate/barrier/once-qualified and chance rolled.
    Side effects: rolls the RNG and disarms once-subs (so call exactly once per event).
    Returns [(sub, src)]; the caller applies effects (allows damage/buff phase split)."""
    if not caster.alive:
        return []                               # 전투불능 유닛은 어떤 트리거도 발동하지 않는다
    # snapshot which gated subs qualify BEFORE firing, so same-event triggers
    # (e.g. transform A->B and B->A) don't chain-cancel within one event.
    ready = [s for s in list(caster.subs)
             if s.event == event and _qualifies(s, caster, current_target)
             and (not s.need_team_barrier or _team_has_barrier(caster, state))
             and (not s.need_self_barrier or caster.barrier > 0)   # 자기 배리어 보유 시만 (오렘 충격역류)
             and (not s.once or s.armed)           # once-sub: 장전된 동안만
             and _turn_ok(s, state)
             and (s.target_gate_stack != "Poisoned" or _is_poisoned(current_target, state))]
    out: list[tuple[Subscription, str]] = []
    for sub in ready:
        if _sub_misses(sub, caster, state):
            continue
        sub.fired_turn = state.turn
        if sub.once:
            sub.armed = False                       # 1회 발동 후 소진 (다음 재발동에 재장전)
        # 액션 판정은 _trigger_src: 기본 발동 / 내기혼신=평타 / 투명인간 on_ex 추가딜=필살기
        src = _trigger_src(caster, sub)
        out.append((sub, src))
    return out


def _fire_subs(caster: Unit, event: str, state: BattleState,
               current_target: Unit | None, skip_action: int | None = None) -> None:
    # Sequential per-sub (roll → apply → next roll) — preserves seeded RNG order even
    # when an earlier sub's effects roll (apply_effect effect-chance). _ready_subs is
    # only for the simultaneous-AoE 2-pass where rolling all up-front IS the intent.
    # snapshot which gated subs qualify BEFORE firing, so same-event triggers
    # (e.g. transform A->B and B->A) don't chain-cancel within one event.
    # skip_action: 이 행동 id 에 설치된 구독은 제외(SKIP_SUBS_INSTALLED_THIS_ACTION — _take_action 만 넘김)
    if not caster.alive:
        return                                  # 전투불능 유닛은 반격 등 어떤 트리거도 발동하지 않는다
    ready = [s for s in list(caster.subs)
             if s.event == event and (skip_action is None or s.installed_action != skip_action)
             and _qualifies(s, caster, current_target)
             and (not s.need_team_barrier or _team_has_barrier(caster, state))
             and (not s.need_self_barrier or caster.barrier > 0)   # 자기 배리어 보유 시만 (오렘 충격역류)
             and (not s.once or s.armed)           # once-sub: 장전된 동안만
             and _turn_ok(s, state)
             and (s.target_gate_stack != "Poisoned" or _is_poisoned(current_target, state))]
    for sub in ready:
        if _sub_misses(sub, caster, state):
            continue
        sub.fired_turn = state.turn
        if sub.once:
            sub.armed = False                       # 1회 발동 후 소진 (다음 재발동에 재장전)
        # 액션 판정은 _trigger_src: 기본 발동 / 내기혼신=평타 / 투명인간 on_ex 추가딜=필살기
        src = _trigger_src(caster, sub)
        reps = _repeat_count(sub, state, caster) if sub.repeat_stack else _gate_reps(caster, sub.gate_stack)
        for _ in range(reps):
            for eff in sub.effects:
                apply_effect(eff, caster, state, current_target, source=src,
                             grantor=sub.grantor)


def _gate_ok(caster: Unit, gate_stack: str | None, gate_count: int, exact: bool = False) -> bool:
    if not gate_stack:
        return True
    if "|" in gate_stack:            # OR-gate: hold any of the listed stacks
        return any(caster.stacks.get(s, 0) > 0 for s in gate_stack.split("|"))
    held = caster.stacks.get(gate_stack, 0)
    return held == gate_count if exact else held >= gate_count


def _qualifies(sub: "Subscription", caster: Unit, target: Unit | None) -> bool:
    # target-gate reads the PRE-action snapshot when set, so a stack the SAME action
    # applies (e.g. 바드 필살이 각흔 부여) doesn't satisfy its own gate that turn.
    tgt_stacks = (target.gate_snap if target is not None and target.gate_snap is not None
                  else (target.stacks if target is not None else {}))
    if not sub.target_gate_stack:
        target_ok = True
    elif sub.target_gate_stack == "Taunt":            # 조롱은 taunt_turns로 추적
        target_ok = target is not None and target.taunt_turns > 0
    elif sub.target_gate_stack == "Poisoned":         # 중독(DoT 보유)은 _fire_subs에서 state로 판정
        target_ok = True
    else:
        target_ok = tgt_stacks.get(sub.target_gate_stack, 0) >= sub.target_gate_count
    # 소모 트리거(던컨 마도집중 제거)는 행동시작 스냅샷으로 게이트 판정 — 같은 행동이 막
    # 올린 스택이 자기 제거를 유발하지 않게 (≥N을 '행동 시작 시점'에 들고 있었어야 소모).
    if sub.consume_gate and sub.gate_stack:
        snap = caster.act_snap if caster.act_snap is not None else caster.stacks
        self_ok = snap.get(sub.gate_stack, 0) >= sub.gate_count
    else:
        self_ok = _gate_ok(caster, sub.gate_stack, sub.gate_count, sub.gate_eq)
    # "target(s) hit"(말폰 파5): 이번 행동 본문이 그 목표물에 실제로 피해를 줬어야 한다 — 피해 없는 버프 행동은 적중 대상이 없다
    if sub.need_hit and (target is None or not any(t is target for t in caster.act_hits)):
        return False
    # own-HP gate (몽규 연쇄 구원): the granted unit must hold the required HP% when it acts.
    if sub.self_hp_op is not None and not _hp_ok(caster, sub.self_hp_op, sub.self_hp_val):
        return False
    return self_ok and target_ok


def _repeat_count(sub: "Subscription", state: BattleState, caster: "Unit | None" = None) -> int:
    """Fire count = enemies' total stacks of sub.repeat_stack (0 -> no fire).
    'own:X' = 발동 유닛 자신의 X 중첩 수(코드XY 도장 패시브 비축 — 필살기 시 비축 중첩 수만큼 추가 피해)."""
    rs = sub.repeat_stack or ""
    if rs.startswith("own:"):
        return caster.stacks.get(rs[4:], 0) if caster is not None else 0
    if rs.startswith("team:"):
        # 'team:X' = 발동 유닛 쪽 팀 전체의 X 중첩 합(와그 파2 — 아군이 공격 시 팀의 【소포】 수만큼). 해석 10449-P1-team-count
        if caster is None:
            return 0
        return sum(u.stacks.get(rs[5:], 0) for u in state.team(caster))
    return sum(u.stacks.get(rs, 0) for u in state.enemies)


def _gate_reps(caster: Unit, gate_stack: str | None) -> int:
    """OR-gate effects fire once per held stack (e.g. 흑구+백구 = Hellhound +2)."""
    if gate_stack and "|" in gate_stack:
        return sum(1 for s in gate_stack.split("|") if caster.stacks.get(s, 0) > 0)
    return 1


def _fire_attack(caster: Unit, events: tuple[str, ...], state: BattleState,
                 current_target: Unit | None, skip_action: int | None = None) -> None:
    """Resolve attack-triggered subs across `events` in TWO passes, ordered to match
    the confirmed in-game rule (파미도/리카노/세숭/멍/제트블랙/신리랑, 오차 0):

    Pass 1 interleaves 발동효과(STAT_TRIGGERED_EFFECT) buffs and triggered (발동)
    DAMAGES in firing order (= subscription install order = 일반 패시브 → 도장
    패시브). 발동효과 is the triggered damage's OWN effect channel, so a proc sees
    only the 발동효과 granted by subs that fired BEFORE it — accumulating in sequence
    (신리랑: 패시브 +60 → 80% proc[+60] → 도장 +30 → 40% proc[+90]; 제트블랙 Still
    Mind +24 → Full Support proc[+24], 1턴차부터).

    Pass 2 applies everything else (ATK/기초ATK/고정ATK such as 전술판독 +30%, 받뎀
    such as 리카노 사이드라인 +12%, stacks). These land AFTER all procs, so a proc
    never sees same-action ATK/받뎀 grants — only carried-over buffs and this skill's
    body effects (applied earlier, before this call).

    Gates are snapshotted and chances rolled ONCE up-front (before any effect), so
    later state changes don't retroactively gate the damage pass.

    skip_action: subs installed by this action id are left out
    (SKIP_SUBS_INSTALLED_THIS_ACTION — only _take_action passes it).
    """
    fired: list[tuple[Subscription, str]] = []
    for event in events:
        # 자기공격 트리거의 배리어게이트는 '행동 전' 배리어(barrier_snap)로 판정 — 이 공격이 부여한
        # 배리어가 같은 공격의 "배리어 보유 시" 게이트를 즉석에서 만족시키지 않도록 (오렘 도장 등).
        bsnap = caster.barrier_snap if caster.barrier_snap is not None else caster.barrier
        for sub in [s for s in list(caster.subs)
                    if s.event == event and (skip_action is None or s.installed_action != skip_action)
                    and _qualifies(s, caster, current_target)
                    and (not s.need_team_barrier or _team_has_barrier(caster, state))
                    and (not s.need_self_barrier or bsnap > 0)
                    and _turn_ok(s, state)
                    and (s.target_gate_stack != "Poisoned" or _is_poisoned(current_target, state))]:
            if _sub_misses(sub, caster, state):
                continue
            sub.fired_turn = state.turn
            src = _trigger_src(caster, sub)
            fired.append((sub, src))
    # 2-패스 순서 (인게임 확정):
    #   Pass 1 — 발동효과(발동딜 자신의 효과 채널) 버프 + 발동딜(DAMAGE)을 발동 순서대로
    #            인라인 적용. 발동효과는 "그 딜보다 앞서 발동한 분"만 반영된다(순차 누적).
    #            예) 신리랑: 패시브 발동효과+60 → 80%딜(60%만) → 도장 발동효과+30 → 40%딜(90%).
    #            (발동 순서 = subs 설치순서 = 일반 패시브 → 도장 패시브)
    #   Pass 2 — ATK·기초ATK·고정ATK(전술판독)·받뎀(리카노 사이드라인) 등 나머지는 모든 발동딜 뒤.
    def _inline(eff: Effect) -> bool:
        return eff.kind == DAMAGE or (eff.kind in (BUFF, DEBUFF)
                                      and eff.stat == STAT_TRIGGERED_EFFECT)
    for inline_pass in (True, False):
        for sub, src in fired:
            if sub.repeat_stack:                    # 중첩 수만큼 반복 — 발동 피해(1패스)·버프/스택(2패스) 모두
                reps = _repeat_count(sub, state, caster)  # EX multi-hit by enemy stacks / own stacks
            else:
                reps = _gate_reps(caster, sub.gate_stack)  # OR-gate: once per held dog
            for _ in range(reps):
                for eff in sub.effects:
                    if _inline(eff) == inline_pass:
                        apply_effect(eff, caster, state, current_target, source=src,
                                     grantor=sub.grantor)


def _fire_time_subs(unit: Unit, state: BattleState) -> None:
    """Fire time-based triggers: every_turn / on_turn / position_periodic."""
    state.cur_action += 1
    state.cur_actor_id = getattr(unit._kit, "char_id", 0)
    state.cur_action_kind = "패시브"
    foes = [u for u in state.foes(unit) if u.alive]
    target = foes[0] if foes else None
    for sub in list(unit.subs):
        # 매 턴 반복형(every_turn/position_periodic)은 전투 시작 턴(1턴)엔 발동 안 함 —
        # 게임은 1턴=기준(0중첩), 다음 아군턴(2턴)부터 누적. on_turn(전투시작 1회성)은 1턴 유지.
        if sub.event == "every_turn":
            fire = sub.param > 0 and state.turn > 1 and state.turn % sub.param == 0
        elif sub.event == "on_turn":
            fire = state.turn == sub.param
        elif sub.event == "position_periodic":
            in_pos = sub.pos == 0 or (unit.slot + 1) == sub.pos
            fire = in_pos and state.turn > 1 and state.turn % max(1, sub.param) == 0
        else:
            continue
        if not fire:
            continue
        # 스택 게이트 시간 트리거("When own X = N stack(s), every M turn(s), …" — 델라크로이 파3 용의 숨결 가호): 발동 때마다 판정
        if not _gate_ok(unit, sub.gate_stack, sub.gate_count, sub.gate_eq):
            continue
        if _sub_misses(sub, unit, state):
            continue
        for eff in sub.effects:
            apply_effect(eff, unit, state, target, source="trigger")


def _peek_token(unit: Unit) -> str | None:
    """다음 로테이션 토큰을 소비하지 않고 본다(_next_token 과 같은 규칙)."""
    if not unit.rotation_prefix and not unit.rotation_loop:
        return None
    i = unit.action_idx
    if i < len(unit.rotation_prefix):
        return unit.rotation_prefix[i]
    if unit.rotation_loop:
        return unit.rotation_loop[(i - len(unit.rotation_prefix)) % len(unit.rotation_loop)]
    return unit.rotation_prefix[-1] if unit.rotation_prefix else None


def _anchor_will_ult(anchor: Unit, state: BattleState) -> bool:
    """궁 맞추기: 앵커가 '이번 턴' 궁을 쓰는가. 이미 행동했으면 실제 사용 여부(turn_exes), 아직이면
    앵커의 방식으로 예측(asap=준비됨 / fixed·strict=다음 토큰이 궁이거나 폴백 예약 상태 + 준비됨).
    앵커는 다른 그룹의 멤버가 될 수 없으므로(검증) 재귀는 없다."""
    if not anchor.alive or not bool(anchor._kit.fatal.effects):  # type: ignore[attr-defined]
        return False
    cid = getattr(anchor._kit, "char_id", 0)
    if anchor.turn_acts > 0:
        return cid in state.turn_exes
    if not _ult_ready(anchor):
        return False
    tok = _peek_token(anchor)
    if anchor.ult_mode == "asap":
        return tok != "defend" or not anchor.ult_keep_def
    if anchor.is_fed_carry:
        return tok != "basic"
    if tok is None:                       # 로테이션 없음 = 준비되면 궁
        return True
    if tok == "fatal":
        return True
    return anchor.ult_mode == "fixed" and anchor.auto_fatal_pending and tok == "basic"


def _sync_anchor_ulted(unit: Unit, state: BattleState) -> bool:
    """연동(궁 맞추기)의 앵커가 이번 턴 '실제로' 궁을 썼는가 — 부여받은 추가 행동에서 궁을 쓸지(sync_bonus_ult)
    판정할 때 쓴다. 예측이 아니라 실적(turn_exes)만 본다: 추가 행동은 앵커의 궁이 만들어 준 것이라 그 시점엔
    앵커가 이미 행동을 마쳤다."""
    anchor = unit.sync_anchor
    if anchor is None or anchor.turn_acts == 0:
        return False
    return getattr(anchor._kit, "char_id", 0) in state.turn_exes   # type: ignore[attr-defined]


def _sync_member(m) -> tuple[int, str, str, bool, bool]:
    """sync_groups 멤버 항목 정규화 — (slot, order) 2-튜플(구 계약) · (slot, order, base, bonus) 4-튜플 ·
    (…, own) 5-튜플 모두 허용. base ∉ {fatal, defend, basic} 이면 fatal, bonus 는 bool 로. bonus 면 order 는 before
    로 강제(부여 규칙). own 미지정이면 base 가 보류(defend/basic)일 때 True(다른 턴은 내 방식대로), fatal 이면 False."""
    seq = list(m) if isinstance(m, (list, tuple)) else [m]
    slot = int(seq[0]) if seq and seq[0] is not None else -1
    order = "after" if len(seq) > 1 and seq[1] == "after" else "before"
    base = seq[2] if len(seq) > 2 and seq[2] in ("fatal", "defend", "basic") else "fatal"
    bonus = bool(seq[3]) if len(seq) > 3 else False
    own = bool(seq[4]) if len(seq) > 4 else base != "fatal"
    if bonus:
        order = "before"
    return slot, order, base, bonus, own


def _next_token(unit: Unit) -> str | None:
    """Next action token from the rotation, or None if no rotation is set."""
    if not unit.rotation_prefix and not unit.rotation_loop:
        return None
    i = unit.action_idx
    unit.action_idx += 1
    if i < len(unit.rotation_prefix):
        return unit.rotation_prefix[i]
    if unit.rotation_loop:
        return unit.rotation_loop[(i - len(unit.rotation_prefix)) % len(unit.rotation_loop)]
    return unit.rotation_prefix[-1] if unit.rotation_prefix else None


def _ran_p4_synergy(ran: "Unit", state: "BattleState") -> None:
    """란 '허물 매미 교전': 방어(란의 기운 보유) 시 포지션4 동료에게 ATK +24%(란 기초ATK 기준, 1턴)
    부여 + 그 동료의 공격이 란을 되먹이도록 표시. (멀티라인 위치부여+이름지목 피드백이라 특수처리)"""
    p4 = next((u for u in state.allies if u.alive and u.slot == 3 and u is not ran), None)
    if p4 is None:
        return
    flat = round(ran.base_atk * 0.24)
    K = 104260024
    p4.buffs = [b for b in p4.buffs if b.key != K]
    p4.buffs.append(Buff(stat=STAT_ATK_FLAT, value=flat, turns=_half_turns(1), src="trigger",
                         key=K, owner=10426, src_skill="허물 매미 교전"))
    p4.ran_p4_src = ran
    p4.ran_p4_turns = _half_turns(1)         # 정확히 1턴 — P4 동료는 란 방어 이후 같은 턴에 공격해야 발동(순서는 우선순위로)
    state.record(ran.name, f"발동 → P4 {p4.name} ATK +{flat:,.0f} · 공격연계 부여 (허물 매미 교전)",
                 src_id=10426, src_skill="허물 매미 교전")


def _ran_p4_feedback(p4: "Unit", state: "BattleState") -> None:
    """포지션4 동료가 공격 시 란에게 되먹임: 발동 스킬 효과 +108%(2턴) + 해일의 송곳니 +5."""
    ran = p4.ran_p4_src
    if ran is None or not getattr(ran, "alive", False):
        p4.ran_p4_src = None
        p4.ran_p4_turns = 0
        return
    K = 104260108
    ran.buffs = [b for b in ran.buffs if b.key != K]
    ran.buffs.append(Buff(stat=STAT_TRIGGERED_EFFECT, value=108.0, turns=_half_turns(2), src="trigger",
                          key=K, owner=10426, src_skill="허물 매미 교전"))
    cap = ran.stack_caps.get("Tidefang", 16) or 16
    ran.stacks["Tidefang"] = min(ran.stacks.get("Tidefang", 0) + 5, cap)
    ran.stack_turns.setdefault("Tidefang", -1)
    state.record(p4.name, "발동 → 란 발동 스킬 효과 +108% 2턴 · 해일의 송곳니 +5 (허물 매미 교전)",
                 src_id=10426, src_skill="허물 매미 교전")
    p4.ran_p4_src = None             # 부여당 1회(다음 공격)로 제한 — 창 닫기
    p4.ran_p4_turns = 0


def _apply_incoming(ally: Unit, attacker: Unit, state: BattleState,
                    pct: float | None = None, label: str | None = None) -> None:
    """피격 데미지 모드: 아군 최대HP의 n%를 데미지로 (배리어 먼저 흡수, HP 1하한).
    반격 발동 '전에' 호출 → 배리어 비례 딜(다라완)·배리어 게이트(오렘)가 소모 후 값으로 판정.
    pct/label: 턴 피해 모드(길드전식 매 턴 n%)가 같은 계산·표시 규칙을 재사용할 때 지정(기본=피격 모드 값)."""
    ally.barrier_pre_hit = None
    pct = state.incoming_hp_pct if pct is None else pct
    if pct <= 0:
        return
    pre = ally.barrier
    raw = ally.max_hp_eff() * pct / 100   # 체퍼뎀(최대HP n%)
    defended = ally.defending                               # 방어 상태면 받는 데미지 50% 감소
    # 정상 공격과 동일하게 곱연산 채널을 모두 적용:
    #   방어 50%↓ × 아군 받는뎀 증감(배리어 보유 -10% 등, 속성 받뎀 포함) × 공격자 주는뎀 증감(다라완 sigil -24% 등)
    taken_mult = ally.incoming_mult(attacker.element)
    dealt_mult = max(0.0, 1 + attacker._sum(STAT_DMG_DEALT) / 100)
    # 공격자 ATK% (길드 제단 414: 보스 ATK +100%) — 피격량은 ATK 비례라 같은 비율로 곱한다.
    # 더미 기본 ATK는 0이라 일반 딜 계산엔 무영향, 피격 데미지 모드(최대HP n%)에서만 작동.
    atk_mult = max(0.0, 1 + attacker._sum(STAT_ATK) / 100)
    dmg = raw * (0.5 if defended else 1.0) * taken_mult * dealt_mult * atk_mult
    # 큰 피격 받뎀(델라크로이 파5): 위 배율을 모두 거친 이번 피격 데미지가 자신 최대 HP의 X%보다 크면 별도 곱으로 −Y%
    # (배리어 흡수 전 값으로 판정 — 해석 10448-P4-bighit)
    big = [{"v": round(b.value, 2), "by": b.owner, "skill": b.src_skill, "over": b.calc["overPct"]}
           for b in ally.buffs if b.stat == STAT_DMG_TAKEN_BIG and b.calc
           and dmg > ally.max_hp_eff() * b.calc["overPct"] / 100]
    if big:
        dmg *= max(0.0, 1 + sum(c["v"] for c in big) / 100)
    absorbed, to_hp = ally.absorb_damage(dmg, floor=0.0 if state.allow_death else 1.0)
    if absorbed > 0:                         # 배리어 소모 발생 → 반격의 "기존 배리어 − 소모" 표시용
        ally.barrier_pre_hit = pre
        ally.barrier_absorbed = absorbed
    # 각 감소 채널을 UI에 개별 표기 (방어 −50% 옆에 받는뎀 −10%·주는뎀 −24% 등)
    taken_g = [{"v": round(b.value, 2), "by": b.owner, "skill": b.src_skill}
               for b in ally.buffs if b.stat == STAT_DMG_TAKEN and b.element == 0]
    taken_g += ally._dmg_taken_cond_comps()      # 스택당/HP게이트 받뎀 (incoming_mult와 동일 항목)
    taken_p = [{"v": round(b.value, 2), "by": b.owner, "skill": b.src_skill, "el": _ELNAME.get(b.element, "")}
               for b in ally.buffs if b.stat == STAT_DMG_TAKEN and b.element != 0 and b.element == attacker.element]
    dealt = [{"v": round(b.value, 2), "by": b.owner, "skill": b.src_skill}
             for b in attacker.buffs if b.stat == STAT_DMG_DEALT]
    atk_comp = [{"v": round(b.value, 2), "by": b.owner, "skill": b.src_skill}
                for b in attacker.buffs if b.stat == STAT_ATK]
    dtail = " (방어 -50%)" if defended else ""
    tail = f" (배리어 흡수 {absorbed:,.0f}" + (f" · HP -{to_hp:,.0f}" if to_hp else "") + ")"
    state.record(ally.name, f"{label or attacker.name} 피격 데미지 {dmg:,.0f}{dtail}{tail}", amount=0,
                 detail={"kind": "incoming", "dmg": round(dmg, 2), "raw": round(raw, 2),
                         "turnDmg": label is not None, "pct": pct,
                         "defended": defended, "absorbed": round(absorbed, 2), "hpLost": round(to_hp, 2),
                         "preBar": round(pre, 2), "remainBar": round(pre - absorbed, 2),
                         "taken": taken_g, "takenP": taken_p, "takenBig": big, "dealt": dealt, "atkPct": atk_comp})
    _die_if_dead(ally, state)


def _die_if_dead(unit: Unit, state: BattleState) -> bool:
    """HP가 0 이하로 떨어졌으면 전투불능 처리(로그 1회 + die()). 반환=이번 호출에서 사망했는지.
    차트 집계 제외를 위해 detail.kind='death'. allow_death=False(회귀 테스트)면 사망 비활성."""
    if not state.allow_death or unit.hp > 0 or unit.died:
        return False
    unit.die()
    state.record(unit.name, "전투불능 — 이탈", amount=0,
                 detail={"kind": "death"})
    return True


def _apply_turn_damage(allies: list, enemies: list, state: BattleState) -> None:
    """턴 피해 모드: 매 턴 종료(적 페이즈 뒤)에 대상 아군이 최대HP의 n% 피해 — 길드전 보스의 매 턴 피해처럼.
    피격 모드와 같은 규칙(배리어 먼저 흡수·방어 시 50%·받뎀 채널)이되 반격(on_attacked)은 안 쏜다(환경 피해).
    대상 수(turn_damage_hits, 1~5): 생존 아군 수 이상이면 전체, 미만이면 **현재 HP% 높은 순** N명(동률은 랜덤).
    무명처럼 자기 HP%에 반응하는 캐릭을 적 피격 설정 없이도 저체력 구간으로 보내는 용도."""
    sched = state.turn_damage
    if not sched:
        return
    i = state.turn - 1
    pct = sched[i] if i < len(sched) else sched[-1]
    if not pct or pct <= 0:
        return
    src = enemies[0] if enemies else None
    if src is None:
        return
    living = [a for a in allies if a.alive]
    n = state.turn_damage_hits
    if n <= 0 or n >= len(living):
        targets = living                                     # 전체(기본) — 종전 동작
    else:
        # HP% 높은 순 N명. 동률은 랜덤(rng.random() 타이브레이크는 유닛당 1회 평가).
        ranked = sorted(living, key=lambda u: (-(u.hp / u.max_hp if u.max_hp else 0.0), state.rng.random()))
        targets = ranked[:n]
    for ally in sorted(targets, key=lambda u: u.slot):
        state.cur_action += 1
        state.cur_actor_id = getattr(ally._kit, "char_id", 0)
        state.cur_action_kind = "피격"
        state.cur_atk_by = "턴 피해"
        state.record(ally.name, f"턴 피해 {pct:g}%", amount=0)   # 그룹 헤더
        _apply_incoming(ally, src, state, pct=pct, label="턴 피해")
    state.cur_atk_by = ""


def _defer_ult_for_uk(unit: Unit, state: BattleState) -> bool:
    """욱영 토글(ally_ult_after): 이 아군이, 궁을 쏘려 대기 중인 인접 욱영(토글 ON) 옆에 있으면 True.
    → 궁을 보류하고 평타 → 욱영 궁 뒤 회복 행동에서 궁(욱영 버프 수령). 욱영이 궁을 이미 쏘면
    (cd>0) False → 회복 행동에서 정상 궁. 인접 = 원형 링(끝은 반대편 끝으로 감쌈)."""
    return any(
        u.ally_ult_after and getattr(u._kit, "char_id", 0) == 10439
        and u.turn_acts == 0 and u.cd_remaining <= 0     # 욱영이 아직 궁 안 쏨(곧 쏨)
        and unit in _adjacent_allies(u, state)
        for u in state.team(unit) if u is not unit and hasattr(u, "_kit")
    )


def _take_action(unit: Unit, state: BattleState, forced_token: str | None = None) -> None:
    """한 유닛의 행동 1회. forced_token("basic"/"fatal"/"defend")이 주어지면 로테이션·fed·
    보류 로직을 전부 건너뛰고 그 행동을 수행한다(고급 설정의 명시 타임라인 모드)."""
    state.cur_action += 1            # each action gets a fresh id (for log grouping)
    state.cur_actor_id = getattr(unit._kit, "char_id", 0) if not unit.is_dummy else 0
    state.cur_action_kind = ""       # set below once the action (fatal/basic/defend) is known
    foes = [u for u in state.foes(unit) if u.alive]
    # target the front foe = lowest battle position (slot), not list order
    target = min(foes, key=lambda u: u.slot) if foes else None
    if unit.is_dummy:
        # enemy phase: the enemy lands N hits, each on a DISTINCT random ally
        # (no ally hit twice), firing their defensive subs (쿼터백/성노 counters).
        # enemy_hits<0 -> 적이 공격 안 함(피격/반격 없음). =0 -> all allies.
        if state.enemy_hits < 0:
            return
        living = [u for u in state.foes(unit) if u.alive]
        if state.enemy_aoe:
            # 전체공격: 아군 전체가 1회 "동시" 피격. 동시 타격이므로 한 아군의 반격(발동딜)은
            # 같은 AoE가 만드는 버프/스택(예: 파미도 쿼터백 지휘선 기초ATK)을 미리 받지 않아야
            # 한다. 그래서 모든 피격 반응을 모은 뒤, 반격(DAMAGE) 먼저 → 버프/스택 나중 2-패스.
            # (순차 피격인 일반 공격은 누적이 맞으므로 아래 else 경로에서 종전대로 처리)
            # 수집: 아군별 피격 헤더를 찍고(각자 고유 action_id), 그 아군의 반응 구독을 모은다.
            # action_id를 함께 저장해, 2-패스로 적용할 때도 각 반응이 "그 아군 피격 그룹" 아래에
            # 표시되도록 한다(표시는 캐릭터별 묶음, 계산은 딜 먼저 2-패스 — 둘을 분리).
            reactions: list[tuple[Unit, Subscription, str, int]] = []
            for ally in sorted(living, key=lambda u: u.slot):
                state.cur_action += 1
                state.cur_actor_id = getattr(ally._kit, "char_id", 0)
                state.cur_action_kind = "피격"
                state.cur_atk_by = unit.name
                state.record(ally.name, f"{unit.name}에게 피격", amount=0)   # 헤더(반응 없어도 표시)
                _apply_incoming(ally, unit, state)   # 피격 데미지(배리어 흡수) — 반격 게이트 판정 전
                aid = state.cur_action
                for ev in ("on_attacked", "on_take_basic"):
                    for sub, src in _ready_subs(ally, ev, state, unit):
                        reactions.append((ally, sub, src, aid))
            last_aid = state.cur_action
            for want_damage in (True, False):          # 반격(딜) = AoE 前 상태로 / 버프·스택은 뒤
                for ally, sub, src, aid in reactions:
                    state.cur_action = aid              # 표시: 해당 아군 피격 그룹으로 복원
                    state.cur_actor_id = getattr(ally._kit, "char_id", 0)
                    state.cur_action_kind = "피격"
                    state.cur_atk_by = unit.name
                    reps = (_repeat_count(sub, state, ally) if (want_damage and sub.repeat_stack)
                            else _gate_reps(ally, sub.gate_stack))
                    for _ in range(reps):
                        for eff in sub.effects:
                            if (eff.kind == DAMAGE) == want_damage:
                                apply_effect(eff, ally, state, unit, source=src,
                                             grantor=sub.grantor)
            state.cur_action = last_aid                 # 그룹 카운터 단조 유지
            state.cur_atk_by = ""
            return
        n = state.enemy_hits if state.enemy_hits > 0 else len(living)

        def _deliver_hit(ally):
            # 순차 피격: 피격 단위로 그룹 + 그로 인한 반격·버프·스택을 누적 처리(정상).
            state.cur_action += 1
            state.cur_actor_id = getattr(ally._kit, "char_id", 0)
            state.cur_action_kind = "피격"
            state.cur_atk_by = unit.name
            state.record(ally.name, f"{unit.name}에게 피격", amount=0)   # 헤더(반응 없어도 표시)
            _apply_incoming(ally, unit, state)   # 피격 데미지(배리어 흡수) — 반격 발동 전
            _fire_subs(ally, "on_attacked", state, unit)
            _fire_subs(ally, "on_take_basic", state, unit)

        if any(u.taunt_turns > 0 for u in living):
            # 조롱: 타격마다 대상을 재평가한다. 조롱을 유지하는 탱커(쿠모야마·다라완 등)는 매 타격
            # 흡수(종전과 동일, RNG 미사용). 조롱이 도중 풀리면(마타야 반격 자세가 한 대 맞고 해제되며
            # 그 안의 조롱도 해제) 남은 타격은 강제 집중에서 풀려, '이번 페이즈에 아직 안 맞은 다른
            # 아군'에게 흩어진다(비-조롱 스프레드와 같은 캡: 아군당 최대 1회 — 더 없으면 남은 타격 소멸).
            hit_slots: set = set()               # 이번 페이즈에 맞은 아군(slot) — 조롱 소진 후 중복 타격 방지
            for _ in range(n):
                alive_now = [u for u in state.allies if u.alive]
                cur_taunters = [u for u in alive_now if u.taunt_turns > 0]
                if cur_taunters:
                    ally = min(cur_taunters, key=lambda u: (u.taunt_since, u.slot))
                else:
                    pool = [u for u in alive_now if u.slot not in hit_slots]
                    if not pool:
                        break                        # 조롱 소진 + 안 맞은 아군 없음 → 남은 타격 없음
                    ally = state.rng.choice(pool)
                hit_slots.add(ally.slot)
                _deliver_hit(ally)
        else:
            n = min(n, len(living))
            chosen = state.rng.sample(living, n) if n < len(living) else living
            for ally in sorted(chosen, key=lambda u: u.slot):
                _deliver_hit(ally)
        state.cur_atk_by = ""
        return

    kit_basic, kit_fatal = unit._kit.basic, unit._kit.fatal  # type: ignore[attr-defined]
    unit.turn_acts += 1
    # 이태호: base 2회 초과 행동(예: 임부언이 준 3번째)은 메인 로테이션을 소비하지 않고
    # fed_action 지정 토큰을 사용(기본 '평'=평타 → 종전 동작과 동일). 임부언 궁의 CD-3로 '궁' 재발동 가능.
    is_bonus = unit.turn_acts > unit.base_actions      # 기본 행동 수 초과 = 외부에서 받은 추가행동
    has_rotation = bool(unit.rotation_prefix or unit.rotation_loop)
    forced_basic = unit.extra_basic and is_bonus
    pulled = False                                      # 외부 확정 쿨 감소로 당긴 필살(아래 '자동 계획 당김')
    if forced_token is not None:
        token, forced_basic = forced_token, False
        # 로테이션 인덱스는 자동 경로와 '똑같이' 소비한다. 안 그러면 이 턴 이후의 자동 진행
        # 턴에서 계획이 통째로 한 턴씩 밀린다(2턴을 지정했더니 팀 전체 궁이 4턴→5턴으로 이동).
        # 자동 경로와 동일하게 기본 행동만 토큰을 먹고, 부여받은 추가 행동은 먹지 않는다.
        if not is_bonus and has_rotation:
            _next_token(unit)
    elif forced_basic:
        # 임부언 추가행동: 이번 턴 지정 토큰(fed_schedule) 우선, 없으면 단일 fed_action(구호환)
        fed_tok = unit.fed_schedule.get(state.turn, unit.fed_action)
        token = _TOKEN_ACTION.get(fed_tok, "basic")
    elif is_bonus and has_rotation and not unit.uk_defer_pending:
        # 고정 플랜이 있는 캐릭이 외부 grant로 얻은 추가행동은 메인 플랜을 소비하지 않는다. 소비하면
        # action_idx가 앞당겨져 이후 모든 턴 계획이 밀린다(궁 턴에 방어를 쓰는 등). 임부언 fed carry는
        # CD가 리셋돼 이 추가행동에서 궁을 쏘는 게 목적이므로 궁, 그 외(욱영 '행동 회복' 등)는 평타.
        # (ally_ult_after ON의 보류-궁 재소비만 예외: 아래 else)
        token = "fatal" if (unit.is_fed_carry and bool(kit_fatal.effects)) else "basic"
        if unit.uk_defer_pull and bool(kit_fatal.effects):
            token, pulled = "fatal", True    # 욱영 보류로 밀린 '당긴 필살' — 욱영이 준 회복 행동에서 쓴다
        unit.uk_defer_pull = False
    else:
        token = _next_token(unit)
        unit.uk_defer_pending = False      # 보류했던 궁 토큰을 이 행동에서 소비 완료

    # 연동(궁 맞추기) '앵커가 준 추가 행동에서 궁': 앵커가 이번 턴 실제로 궁을 썼고 내 궁이 준비돼 있으면
    # 그 추가 행동을 궁으로 쓴다(기본 행동은 sync_base 로 방어/평타 두고 보류한 궁). 명시 타임라인·이태호 fed 는 제외.
    sync_bonus = (is_bonus and forced_token is None and not forced_basic and unit.sync_bonus_ult
                  and bool(kit_fatal.effects) and _ult_ready(unit) and _sync_anchor_ulted(unit, state))
    if sync_bonus:
        token = "fatal"
        unit.sync_missed = False           # 연동 궁이 여기서 나간다 → '준비되면 바로' 재동기 대기 해제

    # 제토(single_ult): 전투당 1회 필살을 '마지막 턴'에 자동 발동. 앞 턴에 이미 썼으면 cd>0라 스킵,
    # 명시 타임라인(forced_token)·추가행동(is_bonus)엔 개입하지 않는다(수동 배치 존중).
    if (unit.single_ult and forced_token is None and not is_bonus and token != "fatal"
            and state.turn >= state.max_turn and unit.cd_remaining <= 0
            and bool(kit_fatal.effects)):
        token = "fatal"

    # ── 궁극기 사용 방식(길드 제단) — 자연 행동에만 개입. 명시 타임라인·추가행동·임부언 fed carry 는 그대로.
    # policy_fatal: None=개입 없음(fixed 기본) / True=이번 행동 궁 / False=이번 행동 궁 금지(폴백 예약도 없음)
    policy_fatal: bool | None = None
    orig_token = token                 # 정책이 토큰을 바꾸기 전 값 — 욱영 보류(defer_uk)의 로테이션 되감기 판정용
    natural = forced_token is None and not forced_basic and not is_bonus and not unit.is_fed_carry
    # 연동은 피더가 CD를 되돌려 주는 캐리(is_fed_carry)의 기본 행동에도 적용한다 — 앵커 궁 턴에 캐리가 먼저 궁을
    # 써 버리면 '평타 → 받은 추가 행동에서 궁 → 피더 궁 → 한 번 더 궁' 흐름이 불가능해진다. 사용 방식(asap 등)은 종전대로 제외.
    sync_natural = forced_token is None and not forced_basic and not is_bonus
    # 연동 적용 여부: sync_own 멤버는 앵커가 이번 턴 궁을 안 쓰면 연동을 적용하지 않고 자기 사용 방식(아래 asap/strict,
    # fixed 면 계획 그대로)으로 간다 — "궁 있으면 바로 쓰다가 앵커 궁 턴에만 방어 → 받은 추가 행동에서 궁".
    sync_on = unit.sync_anchor is not None and not (
        unit.sync_own and not _anchor_will_ult(unit.sync_anchor, state))
    if bool(kit_fatal.effects) and ((sync_natural and sync_on) or (natural and unit.ult_mode != "fixed")):
        ready = _ult_ready(unit)                  # 계획·연동이 요구하는 궁: 확률 쿨 감소 가정 포함
        ready_now = unit.cd_remaining <= 0       # '준비되는 대로'(asap·놓친 연동 재동기): 실제 쿨만
        holding = any(unit.stacks.get(s, 0) > 0 for s in unit.hold_fatal_stacks)
        slot_ok = token != "defend" or not unit.ult_keep_def     # 방어 지정 턴은 기본적으로 지킨다
        if sync_on:
            anchor_ults = _anchor_will_ult(unit.sync_anchor, state)
            if anchor_ults and unit.sync_base != "fatal":
                # 연동 옵션: 앵커 궁 턴엔 내 기본 행동을 방어/평타로 두고 궁은 보류한다(궁은 앵커가 준
                # 추가 행동에서 — sync_bonus_ult). 미준비여도 지정 행동은 지킨다(사용자가 정한 그 턴의 행동).
                token = unit.sync_base
                policy_fatal = False
                # 추가 행동이 안 오면(앵커가 행동 회복을 안 주는 캐릭·미준비) miss=asap 일 때만 준비되는 대로 쓴다.
                # 추가 행동에서 궁이 나가면 그 자리에서 해제(sync_bonus).
                unit.sync_missed = unit.sync_miss == "asap"
            elif anchor_ults and ready and slot_ok:
                policy_fatal, unit.sync_missed = True, False
            elif anchor_ults and not ready:
                if unit.sync_miss == "asap":
                    unit.sync_missed = True    # 준비되는 대로 쓰고 다음부터 다시 맞춤
                policy_fatal = False
            elif unit.sync_missed and ready_now and slot_ok:
                policy_fatal, unit.sync_missed = True, False
            else:
                policy_fatal = False
        elif unit.ult_mode == "asap":
            policy_fatal = ready_now and slot_ok and not holding
        elif unit.ult_mode == "strict":
            policy_fatal = token == "fatal" and ready
        if policy_fatal is True:
            token = "fatal"
        elif policy_fatal is False and token == "fatal":
            token = "basic"
        if policy_fatal is not None:
            unit.auto_fatal_pending = False   # 이 방식들은 '차는 즉시' 폴백을 쓰지 않는다

    # ── 자동 계획 당김(해석 10444-AUTO-pull): 다른 동료의 확정 CD 감소(하쿠이 '자신 제외 아군 필살 CD −1')로 계획보다
    # 일찍 찬 필살은 계획의 보통 공격 자리에서도 바로 쓰고, 주기를 거기서 다시 센다(아래 use_fatal 블록).
    # 자동 로테이션(표준 주기)·fixed·자연 행동·연동 아님에서만. 확정 쿨(cd_sure)을 보므로 제단 확률 감소로 찬 쿨은 당기지
    # 않는다(종전대로 '준비되면 바로'·'성공 가정'의 몫). 외부 확정 감소가 없으면 cd_ext_pull 이 서지 않아 종전과 같다.
    # 임부언 1번 자리 캐리(fed carry)의 자기 행동도 당긴다(sync_natural) — 하쿠이 −1로 찬 필살을 자기 행동에서 쓰고 같은 턴 임부언
    # −3 → 받은 추가 행동에서 한 번 더(종전엔 자동 계획의 보통 공격 칸을 지켜 추가 행동 1회만 필살).
    if (sync_natural and unit.auto_rot and unit.ult_mode == "fixed" and not sync_on and policy_fatal is None
            and token == "basic" and unit.cd_ext_pull and unit.cd_sure <= 0 and unit.cd_remaining <= 0
            and bool(kit_fatal.effects) and not unit.single_ult
            and not any(unit.stacks.get(s, 0) > 0 for s in unit.hold_fatal_stacks)):
        token, pulled = "fatal", True

    if token == "defend":
        state.cur_action_kind = "방어"
        unit.defending = True            # 방어 상태 → 이번 턴 받는 데미지 50% 감소
        state.record(unit.name, "defend (방어)")
        # 란(허물 매미 교전): 방어 전 란의 기운 보유 여부 — on_defend가 제거하기 전에 캡처
        ran_had_gale = getattr(unit._kit, "char_id", 0) == 10426 and unit.stacks.get("Gale Breath", 0) >= 1
        _fire_subs(unit, "on_defend", state, target)
        _fire_subs(unit, "on_action", state, target,
                   skip_action=state.cur_action if SKIP_SUBS_INSTALLED_THIS_ACTION else None)
        if ran_had_gale:
            _ran_p4_synergy(unit, state)
        return

    # 욱영 토글(ally_ult_after): 인접 욱영이 이번 턴 궁을 쏘려 대기 중(cd≤0, 아직 미행동)이면,
    # 이 아군의 궁을 지금 쓰지 않고 '보류' → 평타. 욱영 궁 뒤 회복 행동에서 궁(욱영 버프 받고).
    # rotation 지정 궁이면 인덱스를 되감아 회복 행동에서 재사용(임부언 fed carry는 is_fed_carry로
    # 회복 행동에서 자동 궁이라 되감기 불필요). 욱영이 궁을 쏜 뒤엔 cd>0이라 보류 해제.
    defer_uk = (forced_token is None and not forced_basic and bool(kit_fatal.effects)
                and unit.cd_remaining <= 0 and _defer_ult_for_uk(unit, state))
    if defer_uk and pulled:
        unit.uk_defer_pull, pulled = True, False   # 당긴 필살도 욱영 궁 뒤 회복 행동으로(되감을 궁 토큰은 없다)
    if defer_uk and orig_token == "fatal" and not is_bonus:
        unit.action_idx -= 1             # 궁 토큰 un-read → 회복 행동에서 재사용(자연행동만, 정책이 만든 궁은 제외)
        unit.uk_defer_pending = True     # 회복(추가)행동이 이 궁 토큰을 재소비하도록 표시
    if defer_uk:
        token = "basic"

    if forced_token is not None:
        # 명시 타임라인: 지정한 행동만 수행한다. 궁이 쿨 미충족이면 평타로 내리되 자동 폴백은
        # 예약하지 않는다 — 사용자가 순서를 직접 짠 것이므로 엉뚱한 턴에 궁이 튀어나오면 안 된다.
        use_fatal = token == "fatal" and _ult_ready(unit) and bool(kit_fatal.effects)
    elif (not forced_basic and unit.is_fed_carry and bool(kit_fatal.effects)
            and not (has_rotation and token == "basic")):
        # a feeder (e.g. 임부언) resets this carry's CD mid-turn -> fatal on every
        # CD-ready action (natural + the granted bonus). 단, 사용자가 짠 turn-by-turn 플랜의
        # '평타' 자연행동은 존중한다(명시 플랜이 있으면 그 턴을 앞당겨 궁으로 바꾸지 않음).
        # 계획이 궁을 요구하는 행동이면 확률 쿨 감소 가정(cd_assist)도 본다.
        use_fatal = unit.cd_remaining <= 0 or (token == "fatal" and _ult_ready(unit))
    elif token == "fatal":
        use_fatal = _ult_ready(unit) and bool(kit_fatal.effects)
        if not use_fatal and bool(kit_fatal.effects):
            unit.auto_fatal_pending = True   # 지정 궁이 쿨 미충족으로 불발 → 오토 폴백 예약
    elif token == "basic":
        # 폴백: 앞서 지정 궁이 불발됐으면, 쿨이 차는 대로 자동으로 궁 발동 (오토 전환)
        use_fatal = (unit.auto_fatal_pending and _ult_ready(unit)
                     and bool(kit_fatal.effects))
    else:  # no rotation -> default policy: fatal if ready, unless holding it
        holding = any(unit.stacks.get(s, 0) > 0 for s in unit.hold_fatal_stacks)
        use_fatal = unit.cd_remaining <= 0 and bool(kit_fatal.effects) and not holding

    if policy_fatal is not None:
        use_fatal = policy_fatal          # 궁극기 사용 방식이 최종 결정(fed carry·폴백보다 우선, 자연 행동만)
    if defer_uk:
        use_fatal = False                # 보류: fed carry·폴백 모두 무시하고 이번 행동은 평타

    cid = getattr(unit._kit, "char_id", 0)
    if use_fatal:
        skill, label, event = kit_fatal, "fatal", "on_ex"
        if unit.cd_remaining > 0:           # 확률 쿨 감소 가정으로만 준비된 궁 — 필요한 만큼 성공 처리
            _consume_cd_assist(unit, state)
        unit.cd_remaining = unit.fatal_cd
        unit.cd_sure, unit.uk_defer_pull = unit.fatal_cd, False   # 확정 쿨도 새로 충전
        # 당김 표시: 자기 행동의 필살(계획 칸·당김)이면 주기가 맞으니 소진. 하쿠이 편성에서 1번 자리 캐리가 받은 추가 행동으로 쓴
        # 필살은 쿨을 계획 주기 밖에서 새로 돌리므로 표시를 세워, 다음 자기 행동에서 확정 쿨이 차면 바로 쓰게 한다.
        unit.cd_ext_pull = bool(is_bonus and unit.is_fed_carry and state.team_cut and not pulled)
        unit.cd_bank, unit.cd_opps = 0, []  # 적립은 직전 궁 이후 기회만 — 이번 궁 뒤의 기회는 새로 쌓는다
        unit.auto_fatal_pending = False     # 궁 발동했으니 폴백 예약 해제
        if pulled and unit.rotation_loop:
            # 당긴 필살: 로테이션 주기를 여기서 다시 센다(다음 토큰 = 반복 구간 첫 칸 → 다음 필살은 CD 만큼 뒤)
            unit.action_idx = len(unit.rotation_prefix)
        state.cur_action_kind = "필살기"
        state.turn_exes.add(cid)            # 다양수이 협동: 이 아군이 이번 턴 필살 사용
    else:
        skill, label, event = kit_basic, "basic", "on_basic_attack"
        state.cur_action_kind = "보통공격"
        state.turn_basics.add(cid)          # 이 아군이 이번 턴 평타 사용

    # 란 P4 시너지: 이 동료(포지션4)가 공격(평타/궁)하면 란에게 되먹임
    if unit.ran_p4_src is not None and unit.ran_p4_turns > 0:
        _ran_p4_feedback(unit, state)

    # snapshot the target's stacks BEFORE this action's own effects, so a stack the
    # action applies (바드 필살 -> 각흔) doesn't satisfy its own target-gate this turn.
    if target is not None:
        target.gate_snap = dict(target.stacks)
    # snapshot the actor's OWN stacks too — consume-on-attack gates (던컨 마도집중 소모)
    # read this so a stack the same action just gained doesn't trigger its own removal.
    unit.act_snap = dict(unit.stacks)
    unit.act_hits = []                  # 이번 행동 본문의 적중 대상(need_hit) — 본문 적용 중 _record_hit 이 채운다
    unit.barrier_snap = unit.barrier    # 행동 전 배리어 — 자기공격 트리거의 배리어게이트 판정 기준
    before = len(state.log)
    for eff in skill.effects:
        apply_effect(eff, unit, state, target, source=label)
    # make a fatal cast visible even when it deals no direct damage (only buffs
    # / on-EX triggers), e.g. 하니엘's 성결 -> 종판/성노 fire as 발동 afterwards
    if label == "fatal" and len(state.log) == before:
        state.record(unit.name, "필살 시전 (직접딜 없음 → 버프/발동)")
    # resolve attack procs from the action-specific event then generic on-attack,
    # buffs/stacks first and triggered damages last, so the 발동 damage sees the
    # fully-buffed ATK this same attack granted (e.g. 파미도 Strategic flat)
    # 이 행동이 막 설치한 구독은 제외(행동 id 기준 — SKIP_SUBS_INSTALLED_THIS_ACTION)
    skip = state.cur_action if SKIP_SUBS_INSTALLED_THIS_ACTION else None
    _fire_attack(unit, (event, "on_attack"), state, target, skip_action=skip)
    _fire_subs(unit, "on_action", state, target, skip_action=skip)   # may grant an extra action
    unit.act_snap = None
    unit.act_hits = []
    unit.barrier_snap = None
    if target is not None:
        target.gate_snap = None


def _tick_buffs(state: BattleState) -> None:
    """Tick one half-turn (called after the ally phase and the enemy phase).

    Decrements buff and stack lifetimes; expires those that reach 0.
    """
    for unit in state.allies + state.enemies:
        if unit.cd_immune_turns > 0:              # 시한부 CD 변동 면역 감소(버프와 같은 half-turn 수명)
            unit.cd_immune_turns -= 1
        if unit.ran_p4_turns > 0:                 # 란 P4 피드백 창 감소
            unit.ran_p4_turns -= 1
            if unit.ran_p4_turns <= 0:
                unit.ran_p4_src = None
        if unit.subs:                             # 시한부 리스너(던컨 방어→평타 추가딜 등) 만료 처리
            kept_s = []
            for sub in unit.subs:
                if sub.expires < 0:
                    kept_s.append(sub)
                else:
                    sub.expires -= 1
                    if sub.expires > 0:
                        kept_s.append(sub)
            unit.subs = kept_s
        kept: list[Buff] = []
        for b in unit.buffs:
            if b.turns < 0:
                kept.append(b)
            else:
                b.turns -= 1
                if b.turns > 0:
                    kept.append(b)
        unit.buffs = kept
        # 배리어 인스턴스: 각자 하프턴 감소, 0이면 만료 제거 (turns<0 = 영구)
        if unit.barriers:
            kept_b = []
            for b in unit.barriers:
                if b[1] < 0:
                    kept_b.append(b)
                elif b[1] - 1 > 0:
                    kept_b.append([b[0], b[1] - 1, b[2], b[3]])
            unit.barriers = kept_b
        for name in list(unit.stack_turns):
            t = unit.stack_turns[name]
            if isinstance(t, list):      # 타이머 스택: 중첩마다 개별 만료
                t = [x - 1 for x in t if x - 1 > 0]
                if t:
                    unit.stack_turns[name] = t
                    unit.stacks[name] = len(t)
                else:
                    unit.stacks[name] = 0
                    del unit.stack_turns[name]
            elif t < 0:
                continue                 # permanent state stack
            else:
                unit.stack_turns[name] = t - 1
                if unit.stack_turns[name] <= 0:
                    unit.stacks[name] = 0
                    del unit.stack_turns[name]


def _tick_hots(state: BattleState) -> None:
    """Apply heal-over-time once per turn and decrement their remaining turns."""
    for u in state.allies + state.enemies:
        if not u.hots:
            continue
        state.cur_action += 1                          # group this unit's HoT ticks together
        state.cur_actor_id = getattr(u._kit, "char_id", 0)   # 직전 행동 컨텍스트 상속 방지
        state.cur_action_kind = "지속힐"
        kept = []
        for entry in u.hots:
            tgt, per, turns = entry[0], entry[1], entry[2]
            calc = entry[3] if len(entry) > 3 else None    # 설치 시점 계산식(드릴다운)
            heal_trigger = entry[4] if len(entry) > 4 else True
            if tgt.alive:
                tgt.hp = min(tgt.max_hp, tgt.hp + per)
                u.healing_done += per
                state.record(u.name, f"지속힐 → {tgt.name} {per:,.2f}",
                             src_id=(calc or {}).get("skillId", 0),
                             src_skill=(calc or {}).get("skillName", ""),
                             detail=calc)
                if heal_trigger and HOT_TICK_FIRES_HEAL_RECEIVED:
                    _fire_subs(tgt, "on_heal_received", state, u)
            entry[2] = turns - 1
            if entry[2] > 0:
                kept.append(entry)
        u.hots = kept


def _tick_dots(state: BattleState) -> None:
    """Apply 지속딜(DoT) once per turn, recomputed with current ATK/buffs/받뎀, then
    decrement remaining turns. Uses the 'dot' channel (주는딜·받뎀만, 평타뎀/EX효과 제외)."""
    for u in state.allies + state.enemies:
        if not u.dots:
            continue
        state.cur_action += 1                          # group this unit's DoT ticks together
        state.cur_actor_id = getattr(u._kit, "char_id", 0)
        state.cur_action_kind = "지속딜"
        kept = []
        for entry in u.dots:
            tgt, pct, turns, src_id, src_skill, snap = entry[:6]
            if tgt.alive:
                _record_hit(u, tgt, pct, "dot", "지속", src_id, src_skill, state, snap=snap)
            entry[2] = turns - 1
            if entry[2] > 0:
                kept.append(entry)
        u.dots = kept


def _install_passives(unit: Unit, state: BattleState) -> None:
    """Apply always-on passive effects and register triggers at battle start.

    Stack-definition effects (per_stack:/stack_cap:) are applied FIRST so a stack's
    lifetime (stack_dur) is known before any battle-start gain fires — otherwise the
    on_battle_start grant lands as a permanent stack (골든 열화질보 6중첩)."""
    defs, rest = [], []
    for psv in unit._kit.passives:  # type: ignore[attr-defined]
        for eff in psv.effects:
            (defs if (eff.condition or "").startswith(("per_stack:", "stack_cap:"))
             else rest).append(eff)
    for eff in defs + rest:
        apply_effect(eff, unit, state, None, source="passive")


def _install_altars(active: list[int], allies: list[Unit], state: BattleState) -> None:
    """길드 제단 효과를 전투 시작 시 주입한다(altar.altar_effects 매핑).

    - 스탯형(BUFF/DEBUFF)은 한 번만 적용 — 대상 어휘(allies/allies_healer/all_enemies)가 팀·적 전체를
      가리키므로 아군 첫 유닛을 시전자로 두고 apply_effect 에 맡긴다(source="passive" → 로그 없음).
    - 트리거형(TRIGGER)은 아군 **각자**에게 구독을 설치한다("플레이어 측이 행동 시 … 자신의 …").
      직업 한정 제단(altar.TRIGGER_CLASS — 시즌 2 1032 "수호형 캐릭터 획득")은 그 직업 아군에게만.
    - 402(최대 CD +1)는 킷 수준(harness)에서 처리되어 여기서는 빈 목록이 온다.
    제단마다 새 Effect 객체를 만들므로 같은 효과의 2·3층 중복분은 버프 키가 달라 **합산**된다.
    """
    if not active or not allies:
        return
    for aid in active:
        role = TRIGGER_CLASS.get(aid)
        for eff in altar_effects(aid):
            # 버프 키는 id(effect) — 이 Effect 객체를 전투 동안 살려 두지 않으면 GC 뒤 같은 id가
            # 다음 제단 Effect에 재사용돼 '같은 효과 갱신'으로 오인된다(409·410이 사라지던 버그).
            state.altar_effects.append(eff)
            if eff.kind == TRIGGER:
                for u in allies:
                    if role and u.kind != CLASS_ID[role]:
                        continue
                    # 프로브: 확률 CD감소 등은 '보장'이 아니므로 계획 기준에서 제외 — 단 확률 쿨 감소 가정 유닛은
                    # 굴리지 않고 기회로만 적립하므로(결정론) 설치한다.
                    if eff.chance < 100 and not state.altar_procs and not (
                            u.cd_assist and _prob_cd_amount(eff.sub_effects, u)):
                        continue
                    apply_effect(eff, u, state, None, source="passive")
            else:
                apply_effect(eff, allies[0], state, None, source="passive")
    state.altar_active = list(active)


def _compute_hold_fatal(unit: Unit) -> None:
    """Detect stacks where using fatal is counter-productive.

    A "hold" stack is one the fatal would transform away (an on-EX transform
    whose source it is) AND that enables value on basic attack (gates an
    on-basic trigger). e.g. 이태호's Solar Flight: fatal flips it back to Lunar
    Pounce, but while held each basic farms Qi Surge -> hold fatal, spam basic.
    """
    transform_src: set = set()
    basic_gated: set = set()
    for sub in unit.subs:
        if sub.event == "on_ex":
            for eff in sub.effects:
                if eff.kind == TRANSFORM and eff.stack_name:
                    transform_src.add(eff.stack_name)
        if sub.event == "on_basic_attack" and sub.gate_stack:
            basic_gated.add(sub.gate_stack)
    unit.hold_fatal_stacks = transform_src & basic_gated
    # fatal that grants an extra action to a fixed position feeds that carry
    for eff in unit._kit.fatal.effects:  # type: ignore[attr-defined]
        if eff.kind == EXTRA_ACTION and (eff.target or "").startswith("position_"):
            unit.feeds_position = int(eff.target.split("_")[1])


def _mark_fed_carries(allies: list[Unit]) -> None:
    """One-time: mark carries that a feeder (e.g. 임부언) keeps CD-resetting, so they
    fatal on every CD-ready action (natural + the granted bonus)."""
    for u in allies:
        if u.feeds_position:
            carry = next((a for a in allies if a.slot == u.feeds_position - 1), None)
            # 이태호(extra_basic): fed action stays a 평타, not a forced fatal
            # 제토(cd_immune): 외부 CD 조작 불가 → 피더가 fed-carry로 강제 필살시킬 수 없음
            if (carry is not None and carry is not u and not carry.extra_basic
                    and not carry.cd_immune):
                carry.is_fed_carry = True


_ROLE_KIND = {"Fighter": 1, "Vandal": 5}   # 전사=1, 방해=5 (역할 협동 게이트)


def _check_coordination(allies: list[Unit], state: BattleState) -> None:
    """다양수이 협동 트리거: 자신 제외 [역할] 동료 전원이 이번 턴 [행동]을 마치면 1회 발동."""
    for u in allies:
        if not u.alive:
            continue
        for sub in u.subs:
            if not sub.event.startswith("all_acted:") or id(sub) in state.coord_fired:
                continue
            _, role, action = sub.event.split(":")
            acted = state.turn_basics if action == "basic" else state.turn_exes
            kind = _ROLE_KIND.get(role)        # None = 모든 역할
            peers = [a for a in allies if a is not u and a.alive
                     and (kind is None or a.kind == kind)]
            if not peers or not all(getattr(a._kit, "char_id", 0) in acted for a in peers):
                continue
            state.coord_fired.add(id(sub))      # 이번 턴 1회만
            if _sub_misses(sub, u, state):
                continue
            state.cur_action += 1
            state.cur_actor_id = getattr(u._kit, "char_id", 0)
            state.cur_action_kind = "패시브"
            for eff in sub.effects:
                apply_effect(eff, u, state, None, "trigger", grantor=sub.grantor)


def _prescribed_phase(allies: list[Unit], state: BattleState, entries: list) -> None:
    """명시 타임라인 모드 — 사용자가 지정한 (슬롯, 행동) 순서를 그대로 실행한다.

    행동 예산은 엔진이 쥔다: 유닛당 턴 기본 1회 + 그 턴에 실제로 부여받은 추가 행동
    (임부언 궁→P1 · 욱영 궁→인접 · 이태호 자기 1회, 모두 확률 100%). 예산이 없는 항목은
    건너뛰고 미적용으로 집계하므로, 사용자가 짠 순서가 런타임과 어긋나도 조용히 틀리지 않는다.
    목록에 없는 아군은 그 턴에 행동하지 않는다(의도적 — 사용자가 뺀 것).
    """
    bypos = {u.slot: u for u in allies if u.alive}
    budget = {slot: 1 for slot in bypos}      # 남은 예산 — 행동할 때마다 깎인다
    # 플래너에 보고하는 건 '부여된 총량'. 남은 카운터를 그대로 넘기면 턴이 끝난 뒤 전부 0이라
    # 편집한 턴의 모든 행동이 '실행 안 됨'으로 보이고 추가 버튼이 잠긴다.
    total = dict(budget)
    state.turn_budget[state.turn] = total

    def absorb() -> None:
        """그 사이 부여된 추가 행동을 예산으로 옮긴다 (엔진의 grant 시점을 그대로 따른다)."""
        for v in allies:
            if v.extra_actions > 0:
                budget[v.slot] = budget.get(v.slot, 0) + v.extra_actions
                total[v.slot] = total.get(v.slot, 0) + v.extra_actions
                v.extra_actions = 0

    executed: list = []
    cdok: list[bool] = []
    state.turn_exec[state.turn] = executed
    state.turn_cdok[state.turn] = cdok
    for slot, token in entries:
        absorb()
        unit = bypos.get(slot)
        if unit is None or not unit.alive or token is None:
            # 없는 포지션이거나 해석할 수 없는 행동 — 자리(인덱스)는 유지하고 실행만 건너뛴다.
            # 예산 부족과는 원인이 다르므로 미적용 사유도 따로 남긴다(안 남기면 리포트에서 사라진다).
            state.unapplied[f"지정 항목 무효(빈 자리/알 수 없는 행동): {state.turn}턴"] += 1
            executed.append(False)
            cdok.append(False)
            continue
        # 이 항목 '직전'의 필살 가능 여부. 같은 턴 앞쪽의 방어(히토하·모이루)나 임부언의
        # CD -3이 여기 반영되므로, 플래너가 '방어 → 궁' 같은 수를 막지 않게 된다.
        cdok.append(_ult_ready(unit) and bool(unit._kit.fatal.effects))
        if budget.get(slot, 0) <= 0:
            # 예산 없음 = 아직 부여받지 못했거나 이미 다 썼다. 추가 행동을 그걸 만들어 준
            # 필살기보다 앞에 두면 여기로 온다(부여 시점 이전이라 예산이 아직 0).
            state.unapplied[f"행동 예산 없음: {unit.name} {state.turn}턴"] += 1
            executed.append(False)
            continue
        budget[slot] -= 1
        _take_action(unit, state, forced_token=token)
        # 요청과 실제가 다를 수 있다 — 쿨이 안 찬 궁은 엔진이 평타로 내린다. 무엇이 나갔는지
        # 그대로 기록해 플래너가 '궁 요청했지만 평타로 나감'을 표시할 수 있게 한다.
        executed.append({"필살기": "fatal", "보통공격": "basic", "방어": "defend"}
                        .get(state.cur_action_kind, token))
        _check_coordination(allies, state)
        # 제토(체이닝 행동회복): 이 행동이 유발한 확률 추가행동은 사용자가 지정하지 않아도 그 자리에서
        # 연속 자동 발동(평타·chain 태그). 고급/순서 설정에 '추가턴'을 넣을 필요가 없다.
        guard = 0
        while unit.chain_extra_actions > 0 and guard < 50:
            guard += 1
            unit.chain_extra_actions -= 1
            state.cur_action_chain = True
            _take_action(unit, state, forced_token="basic")
            state.cur_action_chain = False
            _check_coordination(allies, state)
    absorb()
    for v in allies:      # 사용자가 쓰지 않은 추가 행동은 그 턴에 소멸
        v.extra_actions = 0


def _apply_sync_order(queue: list[Unit], state: BattleState) -> list[Unit]:
    """궁 맞추기 그룹: 앵커가 이번 턴 궁을 쓰고 멤버도 준비됐으면, 멤버를 앵커 바로 앞(before)/뒤(after)로
    옮긴다(우선순위·특정 턴 순서보다 우선). 그 외 턴은 순서를 건드리지 않는다."""
    if not any(u.sync_anchor is not None for u in queue):
        return queue
    moved: dict[int, tuple[list[Unit], list[Unit]]] = {}
    skip: set[int] = set()
    for u in queue:
        a = u.sync_anchor
        if a is None or a not in queue or u.cd_remaining > 0 or not _anchor_will_ult(a, state):
            continue
        before, after = moved.setdefault(id(a), ([], []))
        (before if u.sync_order == "before" else after).append(u)
        skip.add(id(u))
    if not moved:
        return queue
    out: list[Unit] = []
    for u in queue:
        if id(u) in skip:
            continue
        before, after = moved.get(id(u), ([], []))
        out.extend(before)
        out.append(u)
        out.extend(after)
    return out


def _order_pending(pending: list[Unit], allies: list[Unit]) -> list[Unit]:
    """한꺼번에 받은 추가 행동의 실행 순서(기본은 우선순위). 피더(필살로 특정 자리 동료의 CD를 되돌리고 추가 행동을
    주는 캐릭 — feeds_position)와 그 캐리가 함께 추가 행동을 받았고 캐리의 궁이 이미 준비돼 있으면, 캐리를 먼저
    행동시킨다. 피더가 먼저 쓰면 준비된 궁 위에 CD 초기화가 덮여 낭비되고, 캐리가 먼저 궁을 쓴 뒤 피더가 되돌려
    줘야 한 턴에 궁이 두 번 나간다. 캐리 궁이 아직 안 찼으면 피더가 먼저(초기화가 필요)라 순서를 바꾸지 않는다."""
    out: list[Unit] = []
    for v in pending:
        if v in out:
            continue
        if v.feeds_position:
            carry = next((a for a in allies if a.slot == v.feeds_position - 1), None)
            if (carry is not None and carry is not v and carry in pending and carry not in out
                    and carry.is_fed_carry and carry.cd_remaining <= 0):
                out.append(carry)
        out.append(v)
    return out


def _ally_phase(allies: list[Unit], state: BattleState) -> None:
    """Run the ally phase as a queue so granted extra actions act right after the
    action that granted them (self-grants like 이태호, or 임부언 -> 아누비로스)."""
    plan = state.turn_plans.get(state.turn) if state.turn_plans else None
    # 빈 목록([])도 '아무도 행동하지 않는 턴'이라는 유효한 지정이다. 미지정(None)만 자동 진행.
    if plan is not None:           # 고급 설정: 이 턴은 명시 타임라인이 우선순위·로테이션을 대체
        _prescribed_phase(allies, state, plan)
        return
    override = state.turn_orders.get(state.turn) if state.turn_orders else None
    if override:
        bypos = {u.slot: u for u in allies if u.alive}
        queue = [bypos[s] for s in override if s in bypos]
        queue += [u for u in sorted(allies, key=lambda x: x.priority)
                  if u.alive and u not in queue]   # any not listed -> base order, appended
    else:
        # 지정한 우선순위 그대로 — 임부언 같은 피더도 강제로 미루지 않는다. 사용자가 임부언을
        # 아누비로스 뒤에 둬야 더블 궁이 되고, 앞에 두면 회복이 낭비됨(아래 EXTRA_ACTION 게이트).
        queue = sorted([u for u in allies if u.alive], key=lambda u: u.priority)
    queue = _apply_sync_order(queue, state)   # 궁 맞추기: 앵커 궁 턴엔 멤버를 앵커 바로 앞/뒤로
    budget = state.turn_budget.setdefault(state.turn, {u.slot: 1 for u in allies if u.alive})
    guard = 0
    while queue and guard < 50:
        guard += 1
        u = queue.pop(0)
        if not u.alive:
            continue
        _take_action(u, state)
        _check_coordination(allies, state)   # 다양수이: 역할 동료 전원 행동 완료 시 발동
        # 제토 도장 체이닝: 확률 자기 추가행동은 그 자리에서 즉시 자동 발동(chain 태그) — 계획에 안 굳힘.
        cg = 0
        while u.chain_extra_actions > 0 and cg < 50:
            cg += 1
            u.chain_extra_actions -= 1
            state.cur_action_chain = True
            _take_action(u, state, forced_token="basic")
            state.cur_action_chain = False
            _check_coordination(allies, state)
        # 외부 grant(임부언/욱영) 추가행동만 큐로 재행동 = 고급 설정에 굳힐 수 있음(우선순위 순)
        pending = _order_pending([v for v in sorted(allies, key=lambda x: x.priority)
                                  if v.alive and v.extra_actions > 0], allies)
        for v in pending:
            v.extra_actions -= 1
            budget[v.slot] = budget.get(v.slot, 0) + 1
        queue[0:0] = pending


def simulate(kits: list[ResolvedKit], n_dummies: int = 1, max_turn: int = 30,
             seed: int = 0, rotations: list[str | None] | None = None,
             slots: list[int] | None = None,
             priorities: list[float] | None = None,
             enemy_hits: int = 0, turn_orders: dict | None = None,
             force_proc: bool = False, enemy_aoe: bool = False,
             dummy_element: int = 0, hp10: bool = False,
             fed_actions: list[str | None] | None = None,
             incoming_hp_pct: int = 0,
             ally_ult_afters: list[bool] | None = None,
             turn_plans: dict | None = None,
             never_proc: bool = False,
             altar: list[int] | None = None,
             ult_policies: list[dict | None] | None = None,
             sync_groups: list[dict] | None = None,
             altar_procs: bool = True,
             turn_damage: list[float] | None = None,
             turn_damage_hits: int = 0,
             allow_death: bool = True,
             auto_rots: list[bool] | None = None) -> BattleState:
    """Run a target-dummy battle and return the final state (with log).

    turn_damage: 턴 피해 모드 — 턴별 아군 전체 최대HP n% 리스트(index=turn-1). None=끔.
    turn_damage_hits: 턴 피해가 때리는 아군 수(1~5). 0/생존 수 이상 = 전체. 미만이면 HP% 높은 순(동률 랜덤).
    allow_death: HP 0 = 전투불능/이탈(기본 True). False면 HP 1 하한(종전 동작 — 회귀 골든 호환).

    rotations: optional per-ally action strings (e.g. '평평방궁|평방궁').
    slots:     battle positions (0-based); dummy targets the lowest slot.
    priorities: action order (lower acts first); defaults to slot.
    altar:     걸려 있는 길드 제단 Id 목록(altar.resolve_altars). None/[] = 미사용(결과 불변).
    ult_policies: 아군별 {"mode": fixed|strict|asap, "keepDef": bool} (None = fixed).
    sync_groups:  [{"anchor": slot, "members": [(slot, "before"|"after")], "miss": wait|asap}] — 슬롯(0-based).
    altar_procs:  False 면 제단 확률 트리거를 설치하지 않는다(플래너 프로브의 보장 CD 기준).
    auto_rots:    아군별 '자동 로테이션(표준 주기)' 여부 — True 면 외부 확정 CD 감소로 찬 필살을 당겨 쓴다
                  (Unit.auto_rot, 해석 10444-AUTO-pull). None = 전부 False(종전 동작).
    """
    allies = []
    for i, kit in enumerate(kits[:5]):
        slot = slots[i] if slots and i < len(slots) else i
        prio = priorities[i] if priorities and i < len(priorities) else slot
        u = make_unit_from_kit(kit, slot, priority=prio)
        u._kit = kit  # type: ignore[attr-defined]
        u.cd_immune = _kit_has_cd_immune(kit)   # 제토: 외부 필살 CD 조작 차단
        u.single_ult = kit.fatal.cd >= 30       # 제토: 전투당 1회 필살 → 마지막 턴 자동 발동
        if rotations and i < len(rotations) and rotations[i]:
            u.rotation_prefix, u.rotation_loop = parse_rotation(rotations[i])
        u.auto_rot = bool(auto_rots and i < len(auto_rots) and auto_rots[i])
        if fed_actions and i < len(fed_actions) and fed_actions[i]:
            fa = fed_actions[i]              # 이태호 임부언 fed 추가행동: dict={turn:토큰}(턴별) 또는 str(단일, 구호환)
            if isinstance(fa, dict):
                u.fed_schedule = {int(k): v for k, v in fa.items() if v}
            else:
                u.fed_action = fa
        if ally_ult_afters and i < len(ally_ult_afters):
            u.ally_ult_after = bool(ally_ult_afters[i])   # 욱영 토글
        pol = ult_policies[i] if ult_policies and i < len(ult_policies) else None
        if isinstance(pol, dict):
            mode = str(pol.get("mode", "fixed"))
            u.ult_mode = mode if mode in ("fixed", "strict", "asap") else "fixed"
            u.ult_keep_def = pol.get("keepDef", True) is not False
            # '준비되면 바로'는 확률 그대로 — 가정은 궁 턴을 정해 둔 방식(fixed·strict)에만
            u.cd_assist = bool(pol.get("assist")) and u.ult_mode != "asap"
        allies.append(u)
    by_slot = {u.slot: u for u in allies}
    for g in (sync_groups or []):        # 궁 맞추기 그룹(슬롯 기준). 검증은 sim_api 에서 끝났다고 본다.
        anchor = by_slot.get(g.get("anchor"))
        if anchor is None:
            continue
        miss = "asap" if g.get("miss") == "asap" else "wait"
        for entry in g.get("members", []):
            slot, order, base, bonus, own = _sync_member(entry)
            m = by_slot.get(slot)
            if m is None or m is anchor:
                continue
            m.sync_anchor, m.sync_miss = anchor, miss
            m.sync_order = order
            m.sync_base, m.sync_bonus_ult, m.sync_own = base, bonus, own
    enemies = [make_dummy(i) for i in range(max(1, min(n_dummies, 5)))]
    for e in enemies:
        e.element = dummy_element        # 더미 속성 → 공격자 속성과 상성 판정
    state = BattleState(allies=allies, enemies=enemies, max_turn=max_turn,
                        rng=random.Random(seed), enemy_hits=enemy_hits, enemy_aoe=enemy_aoe,
                        turn_orders=turn_orders or {}, turn_plans=turn_plans or {},
                        force_proc=force_proc, never_proc=never_proc, altar_procs=altar_procs,
                        hp_schedule=any(_kit_has_hp_gate(u._kit) for u in allies),
                        dummy_element=dummy_element, hp10=hp10, incoming_hp_pct=incoming_hp_pct,
                        turn_damage=turn_damage, turn_damage_hits=turn_damage_hits,
                        allow_death=allow_death,
                        team_cut=any(_kit_has_team_cd_cut(u._kit) for u in allies))

    for u in allies:
        _install_passives(u, state)
    _install_altars(altar or [], allies, state)   # 길드 제단: 패시브 뒤, 상시 버프·트리거로 주입
    for u in allies:
        _compute_hold_fatal(u)
    _mark_fed_carries(allies)

    while state.turn < state.max_turn:
        state.turn += 1
        state.turn_basics.clear()           # 다양수이 협동: 턴별 행동 집계 리셋
        state.turn_exes.clear()
        state.coord_fired.clear()
        if state.hp10:                      # 체력 10% 모드: 더미 HP 10% 고정 → 카라트 저HP 게이트
            for e in enemies:               # (주는딜 +15%×3·추가타 100%, HP<75/<50/<25) 매 턴 전부 발동
                e.hp = e.max_hp * 0.10
        elif state.hp_schedule:             # 카라트 등 HP게이트 캐릭: HP%를 4등분 스케줄로 단계 감소
            pct = _hp_sched_pct(state.turn, state.max_turn)
            for e in enemies:
                e.hp = e.max_hp * pct
        for u in allies:
            # '직전 피격 전 배리어 − 소모' 표시는 그 피격의 적 페이즈 반격(다라완)에만 맞는 값이다. 다음 턴 아군
            # 페이즈의 배리어 비례 딜(시바히코 도장·무명 파5·제단 1020)에 남으면 만료·새 배리어가 빠진 숫자가 보인다.
            u.barrier_pre_hit = None        # 표시 전용(barrierPre) — 데미지 계산은 현재 배리어(caster.barrier)
            if u.alive:
                _fire_time_subs(u, state)   # on_turn-1 CD cut etc. before actions
            u.extra_actions = 0             # reset BEFORE the phase so cross-ally
            u.extra_granted = False         # grants (e.g. 임부언 -> P1) survive
            u.turn_acts = 0                 # actions-taken counter (이태호 3rd = forced 평타)
            u.defending = False             # 방어 상태 리셋 — 이번 턴 방어/Enter Defense 시 다시 설정
        # 그 턴 시작 시점의 '필살 가능' 슬롯 — 플래너가 궁 버튼을 사전 차단하는 근거
        state.turn_ready[state.turn] = [
            u.slot for u in allies
            if u.alive and _ult_ready(u) and bool(u._kit.fatal.effects)]
        # --- ally phase (queue: priority order + granted extra actions) ---
        _ally_phase(allies, state)
        _tick_buffs(state)                   # half-turn tick (after ally phase)
        # --- enemy phase ---
        for u in sorted(enemies, key=lambda x: x.slot):
            if u.alive:
                _take_action(u, state)
        _apply_turn_damage(allies, enemies, state)   # 턴 피해 모드(길드전식 매 턴 n%) — 적 페이즈 뒤, 버프 틱 전
        _tick_buffs(state)                   # half-turn tick (after ally phase)
        _tick_hots(state)                    # heal-over-time (once per turn)
        _tick_dots(state)                    # 지속딜(DoT) (once per turn)
        # fatal cooldown charges one step at turn end
        for u in allies:
            if u.alive and u.cd_remaining > 0:
                u.cd_remaining -= 1
            if u.alive and u.cd_sure > 0:
                u.cd_sure -= 1
        for u in allies + enemies:           # 조롱 지속시간 감소 (아군 어그로·적 딜집중 둘 다)
            if u.taunt_turns > 0:
                u.taunt_turns -= 1
    return state
