"""Parse skill description lines into structured combat effects.

The scraped skill data stores each level's effect as English description text
with ``${argN}`` placeholders plus a ``params`` dict.  We resolve the
placeholders to concrete numbers, then match each line against an ordered
grammar of templates to produce :class:`Effect` objects the engine can execute.

Lines that no template matches are returned as ``Effect(kind="UNPARSED", ...)``
so coverage gaps are explicit and never silently dropped.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ---- effect taxonomy ----------------------------------------------------

# action kinds
DAMAGE = "DAMAGE"            # deal ATK% damage to target
HEAL = "HEAL"               # heal target for ATK% (optionally each turn)
BARRIER = "BARRIER"         # shield = ATK% or HP%
BUFF = "BUFF"               # stat/modifier change (see stat field)
DEBUFF = "DEBUFF"           # negative modifier on enemy target
CC = "CC"                   # crowd control (paralyze/taunt)
STACK = "STACK"             # gain/remove a named stack
TRANSFORM = "TRANSFORM"     # convert all stacks of one status into another
EXTRA_ACTION = "EXTRA_ACTION"  # gain an extra action this turn
COND_DMG = "COND_DMG"       # +dmg-dealt% while the attack target holds a status
CD_MOD = "CD_MOD"           # EX-skill cooldown change
TRIGGER = "TRIGGER"         # conditional wrapper holding sub-effects
MARKER = "MARKER"           # section header / non-mechanical note
ENTER_DEFENSE = "ENTER_DEFENSE"  # 자신을 방어 상태로 전환(다라완 필살) — 받는 데미지 50% 감소
SELF_DAMAGE = "SELF_DAMAGE"  # 자해: 자기 현재 HP의 N% 실제 데미지(무명 필살) — 배리어·받뎀 우회, 0까지 감소(사망 가능)
LIFESTEAL = "LIFESTEAL"     # 흡혈: 피해를 줄 때 그 피해의 N%만큼 자기 HP 회복(무명 파4, HP≦ 게이트)
CD_IMMUNE = "CD_IMMUNE"     # 시한부 필살 CD 변동 면역(임부언 필살: 포지션1 동료 N턴) — 외부·자기·확률·제단 CD 변동 전부 무효
REVIVE = "REVIVE"           # 부활: 사망한 랜덤 아군 1명을 최대HP N%로 되살림(기리안 도장, on_ex 확률 트리거)
UNPARSED = "UNPARSED"       # no template matched -> flagged

# buff stat channels
STAT_ATK = "atk_pct"            # current ATK +x%
STAT_BASE_ATK = "base_atk_pct"  # base ATK +x%
STAT_MAX_HP = "max_hp_pct"
STAT_BASE_MAX_HP = "base_max_hp_pct"
STAT_DMG_DEALT = "dmg_dealt_pct"            # TBonusProperty.damageBonus (all outgoing)
STAT_BASIC_DMG_DEALT = "basic_eff_pct"      # attackEffBonus (basic-attack action)
STAT_EX_EFFECT = "ex_eff_pct"               # skill/ultimateEffBonus (EX action)
STAT_TRIGGERED_EFFECT = "trigger_eff_pct"   # triggerEffBonus (triggered action)
STAT_DMG_TAKEN = "dmg_taken_pct"            # damagedBonus (target side / self defensive)
STAT_DOT_TAKEN = "dot_taken_pct"            # GetOtherDotBonusRate (target side) — DoT 틱에만
STAT_DOT_DEALT = "dot_dealt_pct"            # 지속 데미지 주는 증가 (caster side) — DoT 틱에만
STAT_ATK_FLAT = "atk_flat"                  # flat ATK add (e.g. % of caster base ATK)
STAT_HEAL_RECV = "heal_recv_pct"            # 받는 회복량 증가 (target side, heal/HoT received +x%)
STAT_BAR_RECV = "bar_recv_pct"              # 받는 배리어 효과 증가 (수령자 side, beShieldBonus — 오렘 파1·다라완 파4 모두)
STAT_TYPE_ADV_DMG = "type_adv_dmg_pct"      # 속성 상성 추가뎀 증폭 (제토: 상성 우위일 때만 상성 초과분 +x%)
STAT_DMG_TAKEN_EX = "dmg_taken_ex_pct"      # 필살기(EX 액션) 피격에만 걸리는 받뎀 (길드 제단 401: 보스 필살기 피격 -75%)
STAT_DMG_TAKEN_TRIG = "dmg_taken_trig_pct"  # 발동(트리거 액션) 피격에만 걸리는 받뎀 (길드 제단 시즌 2 426: 보스 발동 스킬 피격 -75%)
STAT_DMG_TAKEN_FLAT = "dmg_taken_flat"      # 열상(코드B 황혼 연사): 대상이 데미지를 받을 때마다(타격·지속 틱 1회당) 부여자
                                            #   기초 ATK N% 고정 데미지 추가. Buff.value = 부여 시점에 고정된 데미지 값
STAT_DMG_TAKEN_BIG = "dmg_taken_big_pct"      # 큰 피격 받뎀: 이번 피격 데미지가 자신 최대 HP의 Effect.big_hit_pct% 보다 클 때만 곱하는
                                            #   받는 데미지 증감(델라크로이 파5 −20%, 일반 받뎀과 별도 곱 — 해석 10448-P4-bighit)
STAT_LIFESTEAL = "lifesteal_pct"            # 흡혈률(TBonusProperty.LifeStealRate): 피해를 줄 때 그 피해의 x%만큼 자기 HP 회복.
                                            #   시한부 부여(적월의 코드B 필살·파4)는 버프 — 같은 줄 재부여는 갱신, 다른 줄은 합산


@dataclass
class Effect:
    """One resolved combat effect parsed from a description line."""

    kind: str
    raw: str                                  # original (resolved) line
    target: str = "target"                    # see targeting vocabulary
    stat: str | None = None                   # for BUFF/DEBUFF channels
    magnitude: float = 0.0                    # percent value (e.g. 135.0)
    of_base_atk: bool = False                 # magnitude is % of caster base ATK
    of_max_hp: bool = False                   # barrier/heal scales off Max HP
    of_barrier: bool = False                  # DAMAGE scales off caster's CURRENT barrier (다라완)
    duration: int = -1                        # turns; -1 = permanent
    max_stacks: int = 1
    chance: float = 100.0                     # trigger probability %
    stack_name: str | None = None             # for STACK / gated triggers
    into_stack: str | None = None             # TRANSFORM target status
    condition: str | None = None              # human-readable trigger condition
    trigger_param: int = 0                    # period (every_turn) or turn number (on_turn)
    trigger_pos: int = 0                       # required position (position_periodic), 1-based
    target_stack: str | None = None           # gate on the attack TARGET's stack
    target_count: int = 0
    target_hp_op: str | None = None            # gate on the attack TARGET's HP%: "lt"/"ge"
    target_hp_val: float = 0.0                 # threshold % for target_hp_op (카라트 HP 게이트)
    self_hp_op: str | None = None              # gate on the OWNER/granted-unit's own HP%: "ge"/"le"/"lt"/"eq"
    self_hp_val: float = 0.0                   # threshold % for self_hp_op (몽규 연쇄 구원: 자HP≧N% 조건)
    force_action: str | None = None            # override action channel ("ex" = "counts as EX Skill damage")
    each_turn: bool = False                     # DAMAGE: 매 턴 데미지(지속딜/DoT) over `duration` turns
    team_barrier: bool = False                  # 발동 조건: 아군 전원이 베리어 보유 (오렘 충격역류)
    awaken_with: str | None = None             # second stack gained together ("awaken X or Y")
    repeat_stack: str | None = None            # repeat N times = enemies' total stacks of this
    positions: list = field(default_factory=list)  # multi-position damage (enemies in Positions X,Y,Z)
    element: int = 0                           # EProp id for element-specific effects (0 = any)
    owner: int = 0                             # char id whose skill this effect belongs to
    src_skill: str = ""                        # KR skill name (for buff-source drill-down)
    sub_effects: list["Effect"] = field(default_factory=list)
    once: bool = False                         # "This effect can only trigger 1 time" — 발동마다 1회만
    self_barrier: bool = False                 # 발동 조건: 자신(발동 유닛)이 배리어 보유 (오렘 충격역류)
    consume_gate: bool = False                 # 게이트를 행동시작 스냅샷 기준으로 (소모 트리거, 던컨 마도집중)
    per_turn: bool = False                     # 트리거 본문에 "(only once per turn)" — 구독이 턴당 1회만 발동(코드XY 파2 행동 +1·CD −1)
    big_hit_pct: float = 0.0                   # STAT_DMG_TAKEN_BIG 의 문턱(자신 최대 HP %) — 이 값보다 큰 피격에만 적용
    barrier_self_amp: bool = False             # 이 '받는 배리어+X%' 버프가 새로 붙는 순간 자기 보유 배리어 소급증폭 (오렘 파1 eff6002 "granted by self")
    gate_eq: bool = False                      # 자기 스택 게이트가 "= N"(정확히 N중첩) — False 면 N중첩 이상
    need_hit: bool = False                     # 트리거: 이번 행동 본문이 목표물에 실제로 피해를 줬을 때만("target(s) hit" — 말폰 파5)

    @property
    def parsed(self) -> bool:
        return self.kind != UNPARSED


# ---- placeholder resolution --------------------------------------------

_PLACEHOLDER = re.compile(r"\$\{(\w+)\}")


def resolve_placeholders(desc: str, params: dict) -> str:
    """Replace ``${argN}`` with the concrete param value (number as string)."""
    def repl(m: re.Match) -> str:
        val = params.get(m.group(1))
        if val is None:
            return m.group(0)
        # render ints without trailing .0
        if isinstance(val, float) and val.is_integer():
            return str(int(val))
        return str(val)
    return _PLACEHOLDER.sub(repl, desc)


# ---- trigger prefixes (recursive) --------------------------------------

_NUM = r"(\d+(?:\.\d+)?)"
_STK = r"stack(?:\(s\)|s)?"          # stack | stack(s) | stacks
_TRN = r"turn(?:\(s\)|s)?"           # turn | turn(s) | turns

# (pattern, condition, spec) — spec tells parse_line how to read the groups:
#   "chance" -> (chance%, body)   "plain" -> (body,)
#   "param"  -> (N, body)         "pos"   -> (position, period, body)
# "On {Basic Attack|EX Skill}, deal damage ..." with NO "trigger:" = an ADDED part of that
# action (세엔/히토하 "보통공격·필살기 시 추가 데미지"), judged as that action (평타뎀/EX효과,
# not 발동효과). The "trigger:" forms keep the 발동 path (멍).
_ON_BASIC_ADD = re.compile(r"^On Basic Attack, ([Dd]eal damage .+)$")
_ON_EX_ADD = re.compile(r"^On EX Skill, ([Dd]eal damage .+)$")


def _trig_window(body: str) -> int:
    """A trailing 'for N turn(s)' on a DAMAGE-body trigger = how long the granted listener
    stays active (a single hit can't hold a multi-turn duration). Returns N, or 0 if none.
    'each turn for N' is a DoT (지속딜), NOT a trigger window — excluded."""
    if re.search(r"each turn", body, re.IGNORECASE):
        return 0
    m = re.search(r"\bfor (\d+) turn(?:\(s\)|s)?", body, re.IGNORECASE)
    return int(m.group(1)) if m else 0
_TRIGGER_PATTERNS: tuple[tuple[re.Pattern, str, str], ...] = (
    (re.compile(rf"^On attack, there is a(?:\(n\))? {_NUM}% chance to trigger: (.+)$"), "on_attack", "chance"),
    # 'trigger:' 없이 확률 데미지가 바로 오는 형태(코드B 월영의 잠행 "…chance to deal damage …") — 같은 확률 트리거
    (re.compile(rf"^On attack, there is a(?:\(n\))? {_NUM}% chance to ([Dd]eal damage .+)$"), "on_attack", "chance"),
    (re.compile(r"^On attack, (?:trigger: )?(.+)$"), "on_attack", "plain"),
    (re.compile(rf"^On Basic Attack, there is a(?:\(n\))? {_NUM}% chance to trigger: (.+)$"), "on_basic_attack", "chance"),
    (re.compile(r"^On Basic Attack, (?:trigger: )?(.+)$"), "on_basic_attack", "plain"),
    (re.compile(rf"^On EX Skill, there is a(?:\(n\))? {_NUM}% chance to trigger: (.+)$"), "on_ex", "chance"),
    (re.compile(r"^On EX Skill, (?:trigger: )?(.+)$"), "on_ex", "plain"),
    (re.compile(rf"^When attacked, there is a(?:\(n\))? {_NUM}% chance to trigger: (.+)$"), "on_attacked", "chance"),
    (re.compile(r"^When attacked, trigger: (.+)$"), "on_attacked", "plain"),
    (re.compile(r"^When taking a Basic Attack, trigger: (.+)$"), "on_take_basic", "plain"),
    (re.compile(r"^Upon receiving healing, trigger: (.+)$"), "on_heal_received", "plain"),  # 다라완 파4(내부 배리어-amp 미모델)
    (re.compile(rf"^When defending, there is a(?:\(n\))? {_NUM}% chance to trigger: (.+)$"), "on_defend", "chance"),
    (re.compile(r"^When defending, (?:trigger: )?(.+)$"), "on_defend", "plain"),
    # 'trigger:' 없는 "On turn 1, gain X." (코드XY 파2 '1턴째에 자신은 【코드Y】 상태') — 같은 1턴 시작 발동
    (re.compile(rf"^On turn {_NUM}, (?:trigger: )?(.+)$"), "on_turn", "param"),
    (re.compile(rf"^Every {_NUM} {_TRN}, trigger: (.+)$"), "every_turn", "param"),
    (re.compile(r"^At the start of battle, trigger: (.+)$"), "on_battle_start", "plain"),
    (re.compile(rf"^When taking an action, there is a(?:\(n\))? {_NUM}% chance to (.+)$"), "on_action", "chance"),
    (re.compile(r"^When taking an action, trigger: (.+)$"), "on_action", "plain"),
    (re.compile(rf"^When in Position {_NUM}, every {_NUM} {_TRN}, (.+)$"), "position_periodic", "pos"),
    # "목표 HP ≥ N% 타격 시" — 더미는 항상 풀HP라 HP 게이트는 항상 참 → on_attack로 처리
    (re.compile(rf"^[Ww]hen hitting target\(s\) with HP (?:≧|>=) {_NUM}%, (?:trigger: )?(.+)$"), "on_attack", "plain"),
    # 적 처치 시 — 더미는 무한HP라 처치 불가 → inert
    (re.compile(r"^On defeating target\(s\), trigger: (.+)$"), "on_defeat", "plain"),
    # 부모 이벤트 없이 떨어진 확률 트리거(분리 잔여) — on_attack로 근사
    (re.compile(rf"^There is a\(n\) {_NUM}% chance to trigger: (.+)$"), "on_attack", "chance"),
)

# gate on the attack TARGET's HP%: "When locked target HP < 25%, BODY" / "...HP ≧ 50%, BODY".
# 카라트: HP 임계 미만/이상에서 주는딜·필살 추가타·표지 빌드가 갈린다.
_THP = re.compile(rf"^When locked target HP (<|≥|≧|>) {_NUM}%, (.+)$")
_HIT_HP = re.compile(rf"^[Ww]hen hitting target\(s\) with HP (<|≥|≧|>) {_NUM}%,\s*(?:trigger: )?(.+)$")
# gate on the OWNER's own HP% (몽규 연쇄 구원·한번에 클리어): "When own HP ≧ 50%, BODY".
# BODY may be a trigger ("when taking an action, trigger: Heal ...") — gated at fire time on the
# granted unit's live HP — or a static self-buff, approximated by the dummy-full-HP assumption.
_OWN_HP = re.compile(rf"^When own HP (<|≤|≦|≥|≧|>|=) {_NUM}%,\s*(.+)$")
_HP_OPS = {"<": "lt", "≤": "le", "≦": "le", "≥": "ge", "≧": "ge", ">": "ge", "=": "eq"}


# team-coordination trigger (다양수이): fires when EVERY ally of a role (except self) has
# used a given action this turn. role = Fighter/Vandal/'' (all); action = basic/EX.
_ALL_ACTED = re.compile(rf"^Except self, when all of own (Fighter |Vandal |)Buddies use (?:a Basic Attack|an EX Skill),\s*(?:there is a(?:\(n\))? {_NUM}% chance to )?(?:trigger: )?(.+)$")
# 같은 en 문형이지만 '협동(전원 행동 시 턴당 1회)'이 아니라 **아군 각자에게 부여된 이벤트 트리거**로 읽는 본문 스택명.
# kr '자신을 제외한 아군 전체 동료에게 부여: 필살기 시, …' · cn '使自身以外的我方全體夥伴獲得：必殺時' 부여 문형이다
# (하쿠이 파3 기원 — 해석 10444-P2-grant-per-ex). 변환 결과 = grant_allies(raw 'Except self' — 엔진이 자신 제외)
# → 각 아군의 on_ex/on_basic_attack 구독 → 본문(부여자에게 스택). 같은 문형의 다양수이·임욱잠은 기존 협동 해석 그대로다
# (전역 재해석은 제안만). 집합에서 빼면 협동(all_acted)으로 돌아간다. 해석 10444-P2-grant-per-ex(precedent).
ALL_ACTED_AS_GRANT = {"Supplication"}

# 최유희 공포의 바람 속격: 평타가 중독(DoT) 보유 대상 적중 시 추가딜 (target 게이트 = Poisoned)
_POISON_HIT = re.compile(rf"^If Basic Attack target\(s\) is/are Poisoned \(DoT\), there is a(?:\(n\))? {_NUM}% chance to trigger: (.+)$")
# "On attack, if target(s) hit is/are Poisoned (DoT), trigger: X" — 공격(보통 공격·필살기)이 **적중한** 목표물이 중독(DoT)
# 보유일 때(말폰 파5, 아군 전체에 부여). 'hit' = 그 행동 본문이 목표물에 피해를 줬어야 한다(need_hit) — 피해 없는 행동은 적중 대상이 없다.
# 엔진 처리(가정: 10447-P4-once-per-attack): 공격 1회에 목표물(맨 앞 적) 1명 기준 1번 — 적중한 중독 대상마다 따로 터지지 않는다.
_POISON_HIT_ON = re.compile(rf"^On (attack|Basic Attack|EX Skill), if target\(s\) hit (?:is/are|is|are) Poisoned \(DoT\), "
                            rf"(?:there is a(?:\(n\))? {_NUM}% chance to )?(?:trigger: )?(.+)$")
_POISON_HIT_EVENT = {"attack": "on_attack", "Basic Attack": "on_basic_attack", "EX Skill": "on_ex"}
# 최유희 독설 반격: 방어 후 평타 피격 시 확률 도트 (1턴 무장 = 방어마다 1회)
_DEFEND_COUNTER = re.compile(rf"^When taking a Basic Attack, there is a(?:\(n\))? {_NUM}% chance to (.+?), for {_NUM} turn\(s\)\.?$")


def _apply_hp_gate(eff: "Effect", op: str, val: float) -> None:
    """Tag the LEAF effects (not the trigger wrappers) so each only applies while the
    target's HP% gate holds. Triggers must still register at battle start; their gated
    subs are checked when they fire."""
    if eff.kind != TRIGGER:
        eff.target_hp_op = op
        eff.target_hp_val = val
    for s in eff.sub_effects:
        _apply_hp_gate(s, op, val)


# stack-gated condition, e.g. "When (own) Strategic Insight ≧ 3 stack(s), on attack, trigger: ..."
# Captures the optional inner event so the gate fires on that event (not just once). "own" optional.
# 수 뒤 'stack(s)' 는 생략될 수 있다("When own Framing ≧ 3, on attack, …" — 말폰 도장 패시브).
_GATE = re.compile(rf"^When (?:own )?(.+?) (?:≧|=) {_NUM}(?: {_STK})?[,:]\s*(on attack|on Basic Attack|on EX Skill|[Ww]hen attacked|[Ww]hen defending|[Ww]hen taking an action)?,?\s*(?:there is a(?:\(n\))? {_NUM}% chance to )?(?:trigger: )?(.+)$")

# gate on the attack TARGET's stack, e.g. "When locked target's Judgment = 1 stack(s), on EX Skill, trigger: ..."
_TGATE = re.compile(rf"^When (?:locked target's|target's|target) (.+?) (?:≧|=) {_NUM} {_STK},\s*(on attack|on Basic Attack|on EX Skill|[Ww]hen attacked|[Ww]hen defending|[Ww]hen taking an action)?,?\s*(?:trigger: )?(.+)$")
# target HAS a named status (presence, ≥1): "When locked target(s) is/are with Chisel Marks, [on X,] [trigger: ]Y"
_TWITH = re.compile(r"^When locked target\(s\) (?:is/are|is|are) with (.+?),\s*(on attack|on Basic Attack|on EX Skill|[Ww]hen attacked|[Ww]hen defending|[Ww]hen taking an action)?,?\s*(?:trigger: )?(.+)$")
# enemy-count gate (evaluated vs the current dummy count): "When enemy alive ≧ 5, <effect>"
_ECOUNT = re.compile(r"^When enemy alive (≧|≦|=|>=|<=) (\d+), (.+)$")

# "With X or Y, <event>, trigger: <body>" — gate that holds while X OR Y is present.
# Names may be quoted; the comma can sit inside the quote ("Whitey,") so consume
# any run of quotes/commas after the second name.
_WITH_OR = re.compile(r'^With [\"“]?(.+?)[\"”]? or [\"“]?(.+?)[,\"”]+\s*(on attack|on Basic Attack|on EX Skill|when attacked)?,?\s*(?:trigger: )?(.+)$')
# "With X, <body>" — conditional self-modifier active while X is held (no event)
_WITH_ONE = re.compile(r'^With [\"“]?(.+?)[\"”]?, (.+)$')
# "On EX Skill, trigger the same number of times as the enemies' total stack(s) of Z: <body>"
_REPEAT = re.compile(r"^On EX Skill, trigger the same number of times as the enemies' total stack\(s\) of (.+?): (.+)$")
# generalized repeat-by-stack-count (own / target / enemies) — fires the body N times
_REP_OWN = re.compile(r"^trigger the same number of times as own stack\(s\) of (.+?): (.+)$")
_REP_TGT = re.compile(r"^trigger the same number of times as the target's stack\(s\) of (.+?): (.+)$")
_REP_BASED = re.compile(r"^based on own (.+?) stack\(s\), trigger: (.+)$")
# suffix-form repeat ("Deal damage X ... the same number of times as own/target's stack(s) of Z").
# Exclude lines still carrying a trigger prefix so the event wrapper (On Basic Attack, ...) is
# peeled first and the repeat wraps only the inner damage, not the whole trigger. 임욱잠.
_REP_SUFFIX = re.compile(r"^(?!.*trigger:)(.+?) the same number of times as (own|target's) stack\(s\) of ([^:]+?)\.?$")
# team-state gate (all allies hold Barrier/HoT/...). 팀 버퍼가 유지하므로 참으로 근사(§비고).
_ALL_WITH = re.compile(r"^When all of own Buddies are with (.+?), (on attack|on Basic Attack|on EX Skill|when taking a Basic Attack|when attacked)?,?\s*(?:there is a(?:\(n\))? \d+% chance to )?(?:trigger: )?(.+)$")
# "(Grant )Buddy in Position N <body>" -> apply <body> to the ally at that position
_POS_BUDDY = re.compile(r"^(?:Grant )?Buddy in Position (\d+) (.+)$")
# "All of own Buddies <body>" (no apostrophe) -> apply <body> to the whole team
_ALL_BUDDIES = re.compile(r"^All of own Buddies (?!')(.+)$")
# "Except self, all of own Buddies' <body>" -> <body>(자기 대상 문형)를 시전자를 뺀 살아 있는 아군에게
# (하쿠이 필살 "Except self, all of own Buddies' EX Skill CD -1 turn(s)." — 자신 제외 아군 남은 필살 CD −1)
_EXCEPT_SELF_BUDDIES = re.compile(r"^Except self, all of own Buddies' (.+)$")

_GATE_EVENT = {
    "on attack": "on_attack", "on Basic Attack": "on_basic_attack",
    "on EX Skill": "on_ex", "when attacked": "on_attacked",
    "when defending": "on_defend", "when taking an action": "on_attack",
    "when taking a Basic Attack": "on_take_basic",
    # capitalized variants (e.g. "...stack(s): When defending,...")
    "When attacked": "on_attacked", "When defending": "on_defend",
    "When taking an action": "on_attack",
}

# 스택 게이트를 구독에 실을 수 있는 시간 트리거(engine._fire_time_subs 가 게이트를 판정한다)
_TIME_GATE_EVENTS = ("every_turn",)

# 게이트 문형의 이벤트 → 'trigger:' 없는 피해 본문의 행동 판정(그 행동의 추가 효과)
_ADDED_EVENT_ACTION = {"on EX Skill": "ex", "on Basic Attack": "basic"}

# "On EX Skill, deal damage X … the same number of times as own stack(s) of Y." ('trigger:' 없음 — 코드XY 도장 패시브 비축).
# 원본 트리 = Y≧1·≧2·≧3 게이트마다 510(필살기 판정) 피해 1회 → 그 행동의 추가 효과 피해를 Y 중첩 수만큼(행동 시점 수).
_ON_ACT_REP_OWN = re.compile(r"^On (EX Skill|Basic Attack), ([Dd]eal damage .+?) the same number of times as own stack\(s\) of ([^:]+?)\.?$")

# "On attack, trigger the same number of times as own team's stack(s) of X: <body>" — 아군 팀이 가진 X 중첩 합만큼 <body>.
# 이벤트 트리거에 반복을 직접 실어(repeat_stack 'team:') 공격 발동 피해가 _fire_attack 1패스(다른 발동 피해와 같은 차례)에서
# 그 공격 시점의 중첩 수로 처리된다. 해석 10449-P1-team-count.
_ON_EVT_REP_TEAM = re.compile(r"^On (attack|Basic Attack|EX Skill), trigger the same number of times as own team's (?:total )?stack\(s\) of (.+?): (.+)$")
_REP_TEAM_EVENT = {"attack": "on_attack", "Basic Attack": "on_basic_attack", "EX Skill": "on_ex"}

# "Except self, all of own Buddies gain N stack(s) of X" — 자신을 뺀 아군에게 스택을 바로 준다(클라우스 도장 패시브).
# 트리거 위임(_GRANT)이 아니라 시전자의 직접 부여라 로그·대상이 '자신 제외 아군'이 된다.
_EXCEPT_SELF_GAIN = re.compile(rf"^Except self, all of own Buddies gain (\d+ {_STK} of .+)$")

# "Grant all of own Buddies: <sub-effect>" — delegates a sub-effect to allies.
_GRANT = re.compile(r"^(?:Grant all of own (?:Buddies|members)|Grant adjacent Buddies|Except self, all of own Buddies gain|For all of own Buddies)[,:]? ?(.+)$")

# team-composition gate: "For all of own Buddies, when the number of Wood Buddies ≧ 3,
# trigger: Own damage dealt +15%." -> all allies get +X% damage dealt while the team
# holds ≥N of that element (비어녹스 특별 시급 두 배).
_TEAM_ELEM_DMG = re.compile(
    rf"^For all of own Buddies, when the number of (Fire|Water|Wood|Light|Dark) Buddies (?:≧|=|>=) {_NUM},"
    rf"\s*trigger: (?:Own )?damage dealt \+{_NUM}%\.?$")
# team element-count gate wrapping any effect: "When the number of Water Buddies ≧ 3, [event,] [trigger: ]X"
_TELEM_GATE = re.compile(r"^When the number of (Fire|Water|Wood|Light|Dark) Buddies (?:≧|=|>=) (\d+), (.+)$")
# team class-count gate wrapping any effect: "When the number of Tank Buddies ≧ 3, X" (아군 팀의 수호 포지션 캐릭터 수≧3)
_TKIND_GATE = re.compile(r"^When the number of (Fighter|Tank|Healer|Support|Vandal) Buddies (?:≧|=|>=) (\d+), (.+)$")


# ---- leaf action patterns ----------------------------------------------
# Each entry: (compiled regex, builder(match) -> Effect). First match wins.

def _f(x: str) -> float:
    return float(x)


def _stk(name: str) -> str:
    """Normalize a stack/status name: drop trailing '(...)' and 'for N turn(s)'."""
    # "(the) following effect[ applied to ...]: X" verbose phrasing -> the real stack name X
    name = re.sub(r"^the following effect[^:]*:\s*", "", name.strip())
    name = re.sub(r"\s*\([^)]*\)\s*$", "", name)
    name = re.sub(r"\s+for \d+ turn(?:\(s\)|s)?\s*$", "", name, flags=re.IGNORECASE)
    return name.strip()


def _opt_dur(m: re.Match, idx: int) -> int:
    g = m.group(idx)
    return int(g) if g else -1


_LEAF_BUILDERS: list[tuple[re.Pattern, "callable"]] = []


def _leaf(pattern: str):
    def deco(fn):
        _LEAF_BUILDERS.append((re.compile(pattern), fn))
        return fn
    return deco


@_leaf(rf"^[Dd]eal damage {_NUM}% of own ATK to (?:enemies in Positions|enemy in ?Position) ([\d ,and]+?)(?:\. If no target exists, attack 1 random enemy instead)?\.?$")
def _b_damage_positions(m):
    # one hit per listed position; an empty position redirects to the front enemy
    # (던컨 찰스 = 단수 "enemy in Position N"; 아누비로스 = "enemies in Positions 1, 3, and 5")
    positions = [int(x) for x in re.findall(r"\d+", m.group(2))]
    return Effect(DAMAGE, m.group(0), target="positions",
                  magnitude=_f(m.group(1)), positions=positions)


@_leaf(rf"^[Dd]eal damage (?:equal to )?{_NUM}% of own ATK to (.+?)(\. This effect counts as EX Skill damage)?(?: each turn for {_NUM} {_TRN}|,? for {_NUM} {_TRN})?\.?$")
def _b_damage(m):
    # "This effect counts as EX Skill damage" -> force the EX (skillEff) channel.
    # "each turn for N turn(s)" -> DoT (지속딜) over N turns; plain "for N" is cosmetic (one-shot).
    each = m.group(4)
    return Effect(DAMAGE, m.group(0), target=_target(m.group(2)), magnitude=_f(m.group(1)),
                  force_action="ex" if m.group(3) else None,
                  each_turn=bool(each), duration=int(each) if each else 0)


# --- subject-less buff bodies (used after a "Buddy in Position N" / "All Buddies" prefix) ---
@_leaf(rf"^(?:Own )?ATK \+{_NUM}% of own base ATK(?: for {_NUM} {_TRN})?\.?$")
def _b_body_atk_of_base(m):
    return Effect(BUFF, m.group(0), target="self", stat=STAT_ATK_FLAT, of_base_atk=True,
                  magnitude=_f(m.group(1)), duration=_opt_dur(m, 2))


@_leaf(r"^EX Skill CD (-?\d+) turn\(s\)\.?$")
def _b_body_cd(m):
    return Effect(CD_MOD, m.group(0), target="self", magnitude=float(m.group(1)))


@_leaf(rf"^[Gg]ain {_NUM} action\(s\)\.?$")
def _b_body_action(m):
    return Effect(EXTRA_ACTION, m.group(0), target="self", magnitude=_f(m.group(1)))


@_leaf(rf"^(?:[Oo]wn )?damage taken (-?{_NUM})%(?: for (own Buddy with the lowest HP%))?(?: for {_NUM} {_TRN})?\.?$")
def _b_body_dmg_taken(m):
    # (-?{_NUM}) nests a group, so: 1=signed mag, 2=inner num, 3=target, 4=turns
    tgt = _target(m.group(3)) if m.group(3) else "self"
    return Effect(BUFF, m.group(0), target=tgt, stat=STAT_DMG_TAKEN,
                  magnitude=float(m.group(1)), duration=_opt_dur(m, 4))


@_leaf(rf"^All enemies (Fire |Water |Wood |Light |Dark )?damage taken \+{_NUM}%(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_all_enemy_dmg_taken(m):
    elem = _ELEM.get((m.group(1) or "").strip().lower(), 0)
    return Effect(DEBUFF, m.group(0), target="all_enemies", stat=STAT_DMG_TAKEN,
                  magnitude=_f(m.group(2)), duration=_opt_dur(m, 3), element=elem,
                  max_stacks=int(m.group(4)) if m.group(4) else 1)


@_leaf(rf"^All of own Buddies' (?:(EX Skill|Basic Attack) )?damage taken (-?{_NUM})%(?: for {_NUM} {_TRN})?\.?$")
def _b_all_buddy_dmg_taken(m):
    # action-specific damage-taken (EX/Basic) collapses to the generic dmg-taken channel
    return Effect(BUFF, m.group(0), target="allies", stat=STAT_DMG_TAKEN,
                  magnitude=float(m.group(2)), duration=_opt_dur(m, 4))


@_leaf(rf"^Adjacent Buddies' (?:(?:EX Skill|Basic Attack) )?damage taken (-?{_NUM})%(?: for {_NUM} {_TRN})?\.?$")
def _b_adjacent_dmg_taken(m):
    # 몽규 연쇄 치료 반응(EX시): 인접 동료 받는뎀 감소 — 자신+인접 슬롯에만 (allies 아님)
    return Effect(BUFF, m.group(0), target="adjacent", stat=STAT_DMG_TAKEN,
                  magnitude=float(m.group(1)), duration=_opt_dur(m, 3))


@_leaf(rf"^([Aa]ll of own Buddies' )?(?:HoT|[Hh]ealing) received \+{_NUM}%(?: for (own Buddy with the lowest HP%))?"
       rf"(?: each turn)?(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_heal_recv(m):
    # 1=allies prefix, 2=mag, 3=lowest-HP target, 4=turns, 5=stacks
    tgt = "allies" if m.group(1) else (_target(m.group(3)) if m.group(3) else "self")
    return Effect(BUFF, m.group(0), target=tgt, stat=STAT_HEAL_RECV,
                  magnitude=_f(m.group(2)), duration=_opt_dur(m, 4),
                  max_stacks=int(_f(m.group(5))) if m.group(5) else 1)


# DoT 전용 채널은 미모델 → 일반 주는딜/받는딜 채널로 근사(§비고)
@_leaf(rf"^Target DoT damage taken \+{_NUM}%(?: for {_NUM} {_TRN})?\.?$")
def _b_dot_taken(m):                          # 지속(도트) 데미지 전용 받뎀증 — 일반 타격엔 무효
    return Effect(DEBUFF, m.group(0), target="target", stat=STAT_DOT_TAKEN,
                  magnitude=_f(m.group(1)), duration=_opt_dur(m, 2))


# 코드B 황혼 연사 「열상」(Vulnerable): "목표물이 데미지를 받을 때 자신 기초 ATK N%의 데미지 추가". 받뎀 %가 아니라
# 대상이 받는 데미지 1회(타격·추가타·지속 틱)마다 붙는 고정 데미지다. 값은 부여 시점 기초 ATK로 고정(사용자 확인 2026-10-04).
@_leaf(rf"^(?:Inflict (.+?): )?Target(?:\(s\))? damage taken \+{_NUM}% of own base ATK(?: for {_NUM} {_TRN})?\.?$")
def _b_dmg_taken_flat(m):
    return Effect(DEBUFF, m.group(0), target="target", stat=STAT_DMG_TAKEN_FLAT, of_base_atk=True,
                  magnitude=_f(m.group(2)), duration=_opt_dur(m, 3),
                  stack_name=_stk(m.group(1) or "Vulnerable"))


@_leaf(rf"^(Own|All of own Buddies') DoT damage dealt \+{_NUM}%(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_dot_dealt(m):                          # 지속(도트) 데미지 전용 주는증가 — 일반 타격엔 무효
    # "All of own Buddies' …" = 아군 전체(자신 포함)에게 같은 시전자측 채널(부여 시점에 DoT 스냅샷이 읽는다)
    return Effect(BUFF, m.group(0), target="self" if m.group(1) == "Own" else "allies",
                  stat=STAT_DOT_DEALT, magnitude=_f(m.group(2)), duration=_opt_dur(m, 3),
                  max_stacks=int(m.group(4)) if m.group(4) else 1)


@_leaf(rf"^All enemies' DoT damage taken \+{_NUM}%(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_all_enemy_dot_taken(m):                # 적 전체 받는 지속 데미지 증가 — DoT 틱에만(대상측, 틱 시점 값)
    # 지속 표기가 없으면 영구(-1). "최대 N중첩" = 같은 줄 재부여마다 1중첩씩 N까지.
    return Effect(DEBUFF, m.group(0), target="all_enemies", stat=STAT_DOT_TAKEN,
                  magnitude=_f(m.group(1)), duration=_opt_dur(m, 2),
                  max_stacks=int(m.group(3)) if m.group(3) else 1)


# 수면 부여 + 받뎀증(sleepBonusDamage) — 게임: 수면 대상은 피격 시 받뎀 +Y%, 그리고 "데미지를 받으면
# 효과 해제"(RemoveSleepState). 즉 받뎀 +Y%는 첫 피격 1회만 적용되고 각성한다(2턴 상시 아님).
# CC(stat="sleep")로 두어 엔진이 Sleep 상태를 부여하고 첫 직접피격에 소비한다. magnitude=받뎀 +Y%.
@_leaf(rf"^There is a(?:\(n\))? {_NUM}% chance to put all enemies to Sleep and their damage taken \+{_NUM}%, for {_NUM} {_TRN}\.?(?: Remove the effect when damage is taken\.?)?$")
def _b_sleep_taken(m):
    return Effect(CC, m.group(0), target="all_enemies", stat="sleep",
                  magnitude=_f(m.group(2)), duration=int(_f(m.group(3))), chance=_f(m.group(1)))


# "데미지를 받으면 효과 해제" — 수면의 각성 조건. CC(sleep)가 첫 피격 소비로 이미 구현하므로 마커.
@_leaf(r"^Remove the effect when damage is taken\.?$")
def _b_sleep_remove_note(m):
    return Effect(MARKER, m.group(0))


# 수면만 부여(받뎀증 없음) — 탐랑 도장OFF 필살. 수면 자체는 딜 무관이나 아군 '수면 시 주는딜+X%'
# (탐랑 파2 COND_DMG stack=Sleep) 게이트를 열어준다. 역시 첫 피격에 각성.
@_leaf(rf"^There is a(?:\(n\))? {_NUM}% chance to put all enemies to Sleep for {_NUM} {_TRN}\.?$")
def _b_sleep_plain(m):
    return Effect(CC, m.group(0), target="all_enemies", stat="sleep",
                  magnitude=0.0, duration=int(_f(m.group(2))), chance=_f(m.group(1)))


@_leaf(rf"^(?:[Oo]wn )?damage dealt \+{_NUM}%(?: for {_NUM} {_TRN})?\.?$")
def _b_body_dmg_dealt(m):
    return Effect(BUFF, m.group(0), target="self", stat=STAT_DMG_DEALT,
                  magnitude=_f(m.group(1)), duration=_opt_dur(m, 2))


@_leaf(rf"^(?:[Oo]wn )?Basic Attack damage(?: dealt)? \+{_NUM}%(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_basic_dmg(m):
    return Effect(BUFF, m.group(0), target="self", stat=STAT_BASIC_DMG_DEALT,
                  magnitude=_f(m.group(1)), duration=_opt_dur(m, 2),
                  max_stacks=int(m.group(3)) if m.group(3) else 1)


@_leaf(r"^(?:Immunity|Immune) to EX Skill CD changes for (\d+) turn\(s\)\.?$")
def _b_cd_immunity_timed(m):
    # 임부언 필살/도장: "Grant Buddy in Position 1 Immunity to EX Skill CD changes for N turn(s)."
    # (_POS_BUDDY가 앞의 "Grant Buddy in Position N "을 벗기고 target=position_N 을 붙인다.)
    # 지속 N턴의 CD 변동 면역 상태 — 엔진이 Unit.cd_immune_turns 로 관리하고, 그동안 대상의 필살 CD를
    # 바꾸는 모든 CD_MOD(아군·자기·제단 확률·성공 가정)를 무효화한다. 필살 사용 시 CD 최대치 재설정은 변동이 아님.
    # 제토의 영구 "Immune to EX Skill CD changes."(기간 없음)는 아래 _b_immune(MARKER → Unit.cd_immune)로 따로 간다.
    return Effect(CD_IMMUNE, m.group(0), target="self", duration=int(m.group(1)))


@_leaf(r"^Immunity to .+$")
def _b_immunity(m):
    return Effect(MARKER, m.group(0))      # CD-change immunity: not modeled (no-op)


@_leaf(r"^Immune to .+$")
def _b_immune(m):
    # 제토 필살: "Immune to EX Skill CD changes" — 스택 획득이 아니라 CD-불변 표식.
    # raw에 "Immune to ... CD"가 있으면 make_unit_from_kit가 Unit.cd_immune=True로 잡아
    # 외부(아군 피더)의 필살 CD 조작을 차단한다. 자기 passive1의 1턴 CD-30은 허용.
    return Effect(MARKER, m.group(0))


@_leaf(rf"^(?:[Oo]wn )?[Tt]ype [Aa]dvantage extra damage \+{_NUM}%(?: for {_NUM} {_TRN})?\.?$")
def _b_type_adv_dmg(m):
    # 제토 만인의 시선(Spotlight≥2): 속성 우위(상성)일 때만 상성 초과분을 +x% 증폭.
    # 정적 self BUFF → 게이트 머신이 Spotlight≥2 cond_buff로 자동 변환. 엔진이 elem>1일 때만 적용.
    return Effect(BUFF, m.group(0), target="self", stat=STAT_TYPE_ADV_DMG,
                  magnitude=_f(m.group(1)), duration=_opt_dur(m, 2))


@_leaf(r"^[Cc]ancel Defense on target\(s\)\.?$")
def _b_cancel_def(m):
    return Effect(MARKER, m.group(0))      # 더미는 방어 미모델 → inert


@_leaf(rf"^Grant Buddy in Position \d+ for \d+ {_TRN}:$")
def _b_pos_grant_header(m):
    return Effect(MARKER, m.group(0))      # 멀티라인 grant 헤더(본문은 다음 줄들에서 파싱) §비고


@_leaf(rf"^Barrier granted (by|to) self \+{_NUM}%(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_barrier_amp(m):
    # 수령자(self)측 '받는 배리어' 증폭(beShieldBonus). 오렘 파1(eff 6002, "granted by self")·
    # 다라완 파4(eff 8003, "granted to self") 모두 자신이 보유/수령하는 배리어에만 +X%(사용자 인게임).
    # "granted by self"가 로컬라이즈상 부여자처럼 읽히나 실제는 오렘 자신의 배리어 증폭이라 수령자측이
    # 맞다. 부여 시점에 tgt(=self) 기준으로만 적용되므로 오렘이 남에게 준 배리어엔 안 붙는다.
    #  · "by self"(오렘 eff6002)만 추가로 '발동 순간 자기 보유 배리어 소급 +X%' 컴포넌트 보유
    #    → barrier_self_amp=True. "to self"(다라완 eff8003)는 소급 없음(향후 받는 배리어만).
    return Effect(BUFF, m.group(0), target="self", stat=STAT_BAR_RECV,
                  magnitude=_f(m.group(2)), duration=_opt_dur(m, 3),
                  max_stacks=int(_f(m.group(4))) if m.group(4) else 1,
                  barrier_self_amp=(m.group(1) == "by"))


@_leaf(rf"^All of own Buddies' Barrier received \+{_NUM}%(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_allies_barrier_recv(m):
    # 아군 전체가 받는 배리어 효과 +X%(델라크로이 파2, 방화선 중첩 수만큼). 수령자측 채널 — 부여 시점 값으로 곱한다(다라완 파4와 같음).
    return Effect(BUFF, m.group(0), target="allies", stat=STAT_BAR_RECV,
                  magnitude=_f(m.group(1)), duration=_opt_dur(m, 2),
                  max_stacks=int(_f(m.group(3))) if m.group(3) else 1)


@_leaf(rf"^[Ww]hen taking damage higher than {_NUM}% of own Max\. HP, own damage taken -{_NUM}%\.?$")
def _b_big_hit_cut(m):
    # 받는 데미지가 자신 최대 HP X%보다 클 때 받는 데미지 −Y%(델라크로이 파5). 그 피격 1회에만 판정 — big_hit_pct 로 표시.
    return Effect(BUFF, m.group(0), target="self", stat=STAT_DMG_TAKEN_BIG,
                  magnitude=-_f(m.group(2)), big_hit_pct=_f(m.group(1)))


@_leaf(rf"^[Dd]eal damage {_NUM}% of Barrier to (.+?)(?:,? for {_NUM} {_TRN})?\.?$")
def _b_barrier_damage(m):
    # 다라완 필살 반격: 현재 배리어 수치의 N%를 데미지로 (ATK 무관). "for N turns"는 트리거 창.
    return Effect(DAMAGE, m.group(0), target=_target(m.group(2)),
                  magnitude=_f(m.group(1)), of_barrier=True)


@_leaf(r"^Enter Defense \(skill effects triggered by Defense won'?t be triggered\)\.?$")
def _b_enter_defense(m):
    # 다라완 필살: 방어상태 전환 → 받는 데미지 50% 감소. 단 일반 방어와 달리 "방어 시"(on_defend)
    # 트리거는 봉인하므로 defending 플래그만 세우고 on_defend는 발동하지 않는다.
    return Effect(ENTER_DEFENSE, m.group(0))


@_leaf(rf"^Enter Defense \(skill effects triggered by Defense won'?t be triggered\), for {_NUM} {_TRN}\.?$")
def _b_enter_defense_granted(m):
    # 몽규 도장: '인접 아군이 공격 시 1턴 방어상태 전환'. 아군 행동상태 강제 전환은 단계적 구현으로
    # 보류 — 파싱만 하고 모델링하지 않는다(inert). 다라완 자기-방어(ENTER_DEFENSE)와 구분하려고
    # 접미사 'for N turn(s)' 형태만 별도로 잡는다. 크라우드 검증 후 도입 예정.
    return Effect(MARKER, m.group(0))


@_leaf(rf"^All of own Buddies' Chance to be (?:Paralyzed|put to Sleep) -{_NUM}%(?: for {_NUM} {_TRN})?\.?$")
def _b_cc_resist(m):
    return Effect(MARKER, m.group(0))      # CC 저항 — 더미전 무관


@_leaf(rf"^[Gg]ain a Barrier {_NUM}% of own (ATK|Max\. HP) for {_NUM} {_TRN}(?:\. This effect can only trigger 1 time)?\.?$")
def _b_gain_barrier(m):
    return Effect(BARRIER, m.group(0), target="self", magnitude=_f(m.group(1)),
                  of_max_hp="HP" in m.group(2), duration=int(m.group(3)),
                  once="can only trigger 1 time" in m.group(0))


@_leaf(r"^If no target exists, .+$")
def _b_fallback_note(m):
    return Effect(MARKER, m.group(0))      # multi-position fallback already handled (no-op)


@_leaf(rf"^[Aa]waken [\"']?(.+?)[\"']? or [\"']?(.+?)[\"']?(?: for {_NUM} {_TRN})?\.?$")
def _b_awaken(m):
    # "awaken X or Y" -> gain both status stacks together (KR: 흑구와 백구 깨움)
    return Effect(STACK, m.group(0), target="self", stack_name=_stk(m.group(1)),
                  awaken_with=_stk(m.group(2)), magnitude=1.0, max_stacks=1,
                  duration=_opt_dur(m, 3))


_ELEM = {"fire": 1, "water": 2, "wood": 3, "light": 4, "dark": 5}


@_leaf(rf"^Target (Dark |Fire |Water |Wood |Light )?damage taken \+{_NUM}% for {_NUM} {_TRN}(?:, up to {_NUM} {_STK})?\.?$")
def _b_target_dmg_taken(m):
    # an element prefix (e.g. "Dark") makes the debuff apply only to that element's hits
    elem = _ELEM.get((m.group(1) or "").strip().lower(), 0)
    return Effect(DEBUFF, m.group(0), target="target", stat=STAT_DMG_TAKEN,
                  magnitude=_f(m.group(2)), duration=int(m.group(3)),
                  max_stacks=int(m.group(4)) if m.group(4) else 1, element=elem)


@_leaf(rf"^Steal {_NUM}% of own base ATK from .+? for {_NUM} {_TRN}, and grant (double of )?it to own Buddy in Position {_NUM} for {_NUM} {_TRN}\.?$")
def _b_steal_grant_pos(m):
    # 루테닉스: steal N% of own base ATK from enemy, grant it (x2 for sigil) to the
    # ally in Position K as a flat ATK buff. (enemy-side steal is moot vs dummy.)
    mag = _f(m.group(1)) * (2 if m.group(3) else 1)
    return Effect(BUFF, m.group(0), target=f"position_{m.group(4)}",
                  stat=STAT_ATK_FLAT, of_base_atk=True, magnitude=mag,
                  duration=int(m.group(5)))


@_leaf(rf"^Heal (.+?) by {_NUM}% of (?:own|their) ATK(?: each turn for {_NUM} {_TRN}|,? for {_NUM} {_TRN})?(?:\. This effect can only trigger 1 time(?: per turn)?)?\.?$")
def _b_heal(m):
    # group 3 = "each turn for N" (heal-over-time); group 4 = "for N" (one-shot)
    return Effect(HEAL, m.group(0), target=_target(m.group(1)),
                  magnitude=_f(m.group(2)), duration=_opt_dur(m, 3))


@_leaf(rf"^Grant (?:a Barrier|all of own Buddies a Barrier|all of own Buddies) ?(?:a )?Barrier? ?{_NUM}% of own (ATK|Max\. HP) to (.+?) for {_NUM} turn\(s\)\.?$")
def _b_barrier_a(m):
    return Effect(BARRIER, m.group(0), target=_target(m.group(3)),
                  magnitude=_f(m.group(1)), of_max_hp="HP" in m.group(2),
                  duration=int(m.group(4)))


@_leaf(rf"^[Gg]rant (.+?) a Barrier {_NUM}% of own (ATK|Max\. HP) for {_NUM} turn\(s\)\.?$")
def _b_barrier_b(m):
    return Effect(BARRIER, m.group(0), target=_target(m.group(1)),
                  magnitude=_f(m.group(2)), of_max_hp="HP" in m.group(3),
                  duration=int(m.group(4)))


@_leaf(rf"^[Gg]rant (?:a |all of own Buddies a )?Barrier {_NUM}% of own (ATK|Max\. HP) to (.+?) for {_NUM} turn\(s\)\.?$")
def _b_barrier_to(m):
    return Effect(BARRIER, m.group(0), target=_target(m.group(3)),
                  magnitude=_f(m.group(1)), of_max_hp="HP" in m.group(2), duration=int(m.group(4)))


@_leaf(rf"^[Gg]rant a Shield to (.+?) equal to {_NUM}% of own (ATK|Max\. HP) for {_NUM} turn\(s\)\.?$")
def _b_shield(m):
    return Effect(BARRIER, m.group(0), target=_target(m.group(1)),
                  magnitude=_f(m.group(2)), of_max_hp="HP" in m.group(3),
                  duration=int(m.group(4)))


@_leaf(rf"^(Own|All of own Buddies'|[A-Z][\w' ]*?'s) base ATK \+{_NUM}%(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_self_base_atk(m):
    # "Own base ATK" -> self; "All of own Buddies' base ATK" -> 팀 전체(투명인간);
    # "Famido's base ATK" (named) -> the grantor
    who = m.group(1)
    tgt = "self" if who == "Own" else ("allies" if who == "All of own Buddies'" else "grantor")
    return Effect(BUFF, m.group(0), target=tgt, stat=STAT_BASE_ATK,
                  magnitude=_f(m.group(2)), duration=_opt_dur(m, 3),
                  max_stacks=int(m.group(4)) if m.group(4) else 1)


@_leaf(rf"^Own ATK \+{_NUM}%(?: for {_NUM} turn\(s\))?(?:, up to {_NUM} stack\(s\))?\.?$")
def _b_self_atk(m):
    return Effect(BUFF, m.group(0), target="self", stat=STAT_ATK,
                  magnitude=_f(m.group(1)), duration=_opt_dur(m, 2),
                  max_stacks=int(m.group(3)) if m.group(3) else 1)


@_leaf(rf"^Own base Max\. HP \+{_NUM}%\.?$")
def _b_self_base_hp(m):
    return Effect(BUFF, m.group(0), target="self", stat=STAT_BASE_MAX_HP, magnitude=_f(m.group(1)))


@_leaf(rf"^(Own|All of own Buddies') damage dealt \+{_NUM}%(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_dmg_dealt(m):
    tgt = "self" if m.group(1) == "Own" else "allies"
    return Effect(BUFF, m.group(0), target=tgt, stat=STAT_DMG_DEALT,
                  magnitude=_f(m.group(2)), duration=_opt_dur(m, 3),
                  max_stacks=int(m.group(4)) if m.group(4) else 1)


@_leaf(rf"^(Own|All of own Buddies'|Adjacent Buddies') Basic Attack damage dealt \+{_NUM}%(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_basic_dmg(m):
    g1 = m.group(1)
    tgt = "self" if g1 == "Own" else ("adjacent" if g1.startswith("Adjacent") else "allies")
    return Effect(BUFF, m.group(0), target=tgt, stat=STAT_BASIC_DMG_DEALT,
                  magnitude=_f(m.group(2)), duration=_opt_dur(m, 3),
                  max_stacks=int(m.group(4)) if m.group(4) else 1)


@_leaf(rf"^Own damage taken -{_NUM}% for {_NUM} turn\(s\)\.?$")
def _b_self_dmg_taken(m):
    return Effect(BUFF, m.group(0), target="self", stat=STAT_DMG_TAKEN,
                  magnitude=-_f(m.group(1)), duration=int(m.group(2)))


@_leaf(rf"^(All of own (?:(?:Fighter|Vandal|Support|Healer|Tank|Fire|Water|Wood|Light|Dark) )?Buddies|Adjacent Buddies)' ATK \+{_NUM}%(?: of own base ATK)?(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_team_atk(m):
    of_base = "of own base ATK" in m.group(0)   # 욱영 추적신호: 인접 동료 ATK += (욱영 기초ATK의 N%)
    # ", up to N stack(s)" = 같은 줄 재부여(중첩 수만큼 반복 등)가 N중첩까지 쌓인다
    return Effect(BUFF, m.group(0), target=_target(m.group(1)),
                  stat=STAT_BASE_ATK if of_base else STAT_ATK, of_base_atk=of_base,
                  magnitude=_f(m.group(2)), duration=_opt_dur(m, 3),
                  max_stacks=int(m.group(4)) if m.group(4) else 1)


@_leaf(rf"^All of own ((?:(?:Fighter|Vandal|Support|Healer|Tank|Fire|Water|Wood|Light|Dark) )?Buddies)' Max\. HP \+{_NUM}%(?: for {_NUM} {_TRN})?\.?$")
def _b_team_hp(m):
    return Effect(BUFF, m.group(0), target=_target("all of own " + m.group(1)),
                  stat=STAT_MAX_HP, magnitude=_f(m.group(2)), duration=_opt_dur(m, 3))


@_leaf(rf"^[Hh]eal (.+?) by {_NUM}% of (?:his|their|own) (?:Max\. )?HP(?: each turn for {_NUM} {_TRN}| for {_NUM} {_TRN})?\.?$")
def _b_heal_hp(m):
    # heal based on a % of (max) HP rather than ATK; approximate with target Max HP
    return Effect(HEAL, m.group(0), target=_target(m.group(1)), magnitude=_f(m.group(2)),
                  duration=_opt_dur(m, 3), of_max_hp=True)


@_leaf(rf"^[Hh]eal {_NUM}% of (?:his|their|own) (?:Max\. )?HP\.?$")
def _b_heal_hp_self(m):
    # no explicit target ("heal 25% of his HP") -> the lowest-HP ally (healer context)
    return Effect(HEAL, m.group(0), target="ally_lowest_hp", magnitude=_f(m.group(1)), of_max_hp=True)


# 자신 풀HP 조건은 더미전에서 피격 여부에 따라 달라 단순화 어려움 -> 인식만 (스테이지/HP추적 시 구현). §비고
@_leaf(r"^At full HP, .+$")
def _b_full_hp(m):
    return Effect(MARKER, m.group(0))


@_leaf(rf"^All of own Buddies' Triggered Skill effect \+{_NUM}% for {_NUM} {_TRN}\.?$")
def _b_team_trig(m):
    return Effect(BUFF, m.group(0), target="allies", stat=STAT_TRIGGERED_EFFECT,
                  magnitude=_f(m.group(1)), duration=int(m.group(2)))


@_leaf(rf"^(?:[Oo]wn |All of own Buddies' |[A-Z][\w']*?'s )?(?:Triggered [Ss]kill|EX Skill) effect \+{_NUM}%(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_eff_bonus(m):
    is_ex = "EX Skill" in m.group(0)
    tgt = "allies" if m.group(0).startswith("All of own Buddies") else "self"
    return Effect(BUFF, m.group(0), target=tgt,
                  stat=STAT_EX_EFFECT if is_ex else STAT_TRIGGERED_EFFECT,
                  magnitude=_f(m.group(1)), duration=_opt_dur(m, 2),
                  max_stacks=int(m.group(3)) if m.group(3) else 1)


# 마타야 파세: locked target의 이 디버프 스택 1중첩당 필살기효과 +N% (목표물 스택 스케일).
# 기존 EX 스케일(제토 등)은 전부 '자기' 스택 기반이라, 데미지 시점 target.stacks를 읽는
# 별도 채널(per_target_stack)로 심는다 — 엔진이 outgoing_mult/_record_hit에서 반영한다.
@_leaf(rf"^For each stack of (.+?) on locked target\(s\), (?:.+?'s )?EX Skill effect \+{_NUM}%\.?$")
def _b_target_stack_ex(m):
    return Effect(BUFF, m.group(0), target="self", stat=STAT_EX_EFFECT,
                  magnitude=_f(m.group(2)), condition=f"per_target_stack:{_stk(m.group(1))}")


@_leaf(rf"^Target damage taken \+{_NUM}% for {_NUM} turn\(s\)\.?$")
def _b_target_dmg_taken(m):
    return Effect(DEBUFF, m.group(0), target="target", stat=STAT_DMG_TAKEN,
                  magnitude=_f(m.group(1)), duration=int(m.group(2)))


@_leaf(rf"^Target damage dealt -{_NUM}% for {_NUM} turn\(s\)\.?$")
def _b_target_dmg_dealt(m):
    return Effect(DEBUFF, m.group(0), target="target", stat=STAT_DMG_DEALT,
                  magnitude=-_f(m.group(1)), duration=int(m.group(2)))


# 투명인간: 단일 대상 ATK 다운 (적 전체판은 _b_enemy_atk_down)
@_leaf(rf"^Target ATK -{_NUM}% for {_NUM} {_TRN}(?:, up to {_NUM} {_STK})?\.?$")
def _b_target_atk_down(m):
    return Effect(DEBUFF, m.group(0), target="target", stat=STAT_ATK,
                  magnitude=-_f(m.group(1)), duration=int(m.group(2)),
                  max_stacks=int(m.group(3)) if m.group(3) else 1)


@_leaf(rf"^There is a\(n\) {_NUM}% chance to Paralyze (.+?) for {_NUM} turn\(s\)\.?$")
def _b_paralyze(m):
    return Effect(CC, m.group(0), target=_target(m.group(2)), stat="paralyze",
                  duration=int(m.group(3)), chance=_f(m.group(1)))


@_leaf(rf"^Gain Taunt(?: for {_NUM} turn\(s\))?\.?$")
def _b_taunt(m):
    # 쿠모야마: 자신에게 조롱 -> 적이 이 탱커를 강제 타격. 지속 미표기(마타야 반격 자세
    # 블록 "Gain Taunt.")는 스탠스 수명(1턴)에 묶이므로 기본 1턴으로 둔다.
    return Effect(CC, m.group(0), target="self", stat="taunt",
                  duration=int(m.group(1)) if m.group(1) else 1)


@_leaf(rf"^(.+?) gains?(?:/gain)? Taunt(?: for {_NUM} {_TRN})?\.?$")
def _b_taunt_target(m):
    # 리카노: 적 목표물에게 조롱 -> 플레이어 단일/포지션 공격이 그 적에 딜집중
    return Effect(CC, m.group(0), target=_target(m.group(1)), stat="taunt",
                  duration=_opt_dur(m, 2) if _opt_dur(m, 2) > 0 else 1)


# "Own current EX Skill CD -N" (하쿠이 파5) = 남은 CD 감소 — 'current' 는 최대 CD 가 아니라는 표기일 뿐 같은 CD_MOD.
# 절 분리 뒤 소문자 'own …'·단수 'turn.'(코드XY 파2 "…, and own current EX Skill CD -1 turn.")도 같은 효과
@_leaf(rf"^(?:[Oo]wn )?(?:current )?EX Skill CD -{_NUM} {_TRN}\.?$")
def _b_cd(m):
    return Effect(CD_MOD, m.group(0), target="self", magnitude=-_f(m.group(1)))


@_leaf(r"^[Gg]ain (\d+) actions?(?: \(only once per turn\))?\.?$")
def _b_gain_action(m):
    return Effect(EXTRA_ACTION, m.group(0), target="self", magnitude=float(m.group(1)))


@_leaf(r"^Adjacent Buddies gain (\d+) action(?:\(s\)|s)?\.?$")   # 욱영 도장: 인접 동료 행동 횟수 회복
def _b_adjacent_gain_action(m):
    return Effect(EXTRA_ACTION, m.group(0), target="adjacent", magnitude=float(m.group(1)))


@_leaf(rf"^[Gg]ain {_NUM} {_STK} of (.+?)(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_stack_gain_self(m):
    # no explicit "up to N" -> cap at the number gained (markers stay at 1)
    return Effect(STACK, m.group(0), target="self", stack_name=_stk(m.group(2)),
                  magnitude=_f(m.group(1)), duration=_opt_dur(m, 3),
                  max_stacks=int(m.group(4)) if m.group(4) else int(_f(m.group(1))))


@_leaf(rf"^{_NUM} {_STK} of (.+?)(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?\.?$")
def _b_bare_stack(m):
    # bare "N stack(s) of X ..." (e.g. after 'Grant all buddies') -> stack gain
    return Effect(STACK, m.group(0), target="self", stack_name=_stk(m.group(2)),
                  magnitude=_f(m.group(1)), duration=_opt_dur(m, 3),
                  max_stacks=int(m.group(4)) if m.group(4) else int(_f(m.group(1))))


@_leaf(rf"^(.+?) gains?(?:/gain)? {_NUM} {_STK} of (.+?)(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?(?:, for \d+(?:\.\d+)? {_TRN})?\.?$")
def _b_stack_gain_other(m):
    # 끝의 ", for N turn(s)" = 트리거 창(비캡처) — 이게 없으면 스택명이 "X for 2 turn(s),"로 오염됨 (다라완 Wavetime)
    return Effect(STACK, m.group(0), target=_target(m.group(1)), stack_name=_stk(m.group(3)),
                  magnitude=_f(m.group(2)), duration=_opt_dur(m, 4),
                  max_stacks=int(m.group(5)) if m.group(5) else int(_f(m.group(2))))


@_leaf(rf"^(.+?) gains?/gain (.+?)(?: for {_NUM} {_TRN})?\.?$")
def _b_mark_apply(m):
    return Effect(STACK, m.group(0), target=_target(m.group(1)),
                  stack_name=_stk(m.group(2)), magnitude=1.0, max_stacks=1,
                  duration=_opt_dur(m, 3))


@_leaf(rf"^[Rr]emove {_NUM} stack\(s\) of the following effect from self: (.+?)\.?$")
def _b_stack_remove_n(m):
    # remove N stacks of a named effect from self (partial, not clear-all)
    return Effect(STACK, m.group(0), target="self", stack_name=_stk(m.group(2)), magnitude=-_f(m.group(1)))


# 부분 제거 "Remove N stack(s) of X from Y" (투명인간 네온 표식 3 소모) — 전량 제거보다 먼저 매칭.
# 아래 _b_stack_remove의 `(.+?)`가 "3 stack(s) of Neon Mark"를 통째로 스택명으로 먹는 걸 막는다.
# (위 _b_stack_remove_n은 "...of the following effect from self:" 표현 전용이라 별개)
@_leaf(rf"^[Rr]emove {_NUM} {_STK} of (.+?) from (self|locked target\(s\)|locked target|target.*?)\.?$")
def _b_stack_remove_n_from(m):
    return Effect(STACK, m.group(0), target=_target(m.group(3)),
                  stack_name=_stk(m.group(2)), magnitude=-_f(m.group(1)))


# "Remove N stack of X from <Name>(, up to M stack(s))." — 부여받은 아군의 트리거가 부여자(이름) 쪽 중첩을 N개 줄인다
# (클라우스 파3 '방어 시 클라우스의 【선물 룰렛】 1중첩 감소'). 끝의 상한은 스택 상한 표기일 뿐이다.
@_leaf(rf"^[Rr]emove {_NUM} {_STK} of (.+?) from ([A-Z][A-Za-z.]*(?: [A-Z][A-Za-z.]*)*)(?:, up to {_NUM} {_STK})?\.?$")
def _b_stack_remove_n_named(m):
    return Effect(STACK, m.group(0), target=_target(m.group(3)), stack_name=_stk(m.group(2)),
                  magnitude=-_f(m.group(1)), max_stacks=int(m.group(4)) if m.group(4) else 1)


# "Remove X( and Y) from all of own Buddies / all enemies" — 한쪽 진영 전원의 스택 전량 제거(클라우스 파2 필살기 시).
@_leaf(r"^[Rr]emove (.+?) from (all of own Buddies|all enemies)\.?$")
def _b_stack_remove_side(m):
    return Effect(STACK, m.group(0), target=_target(m.group(2)),
                  stack_name=_stk(m.group(1)), magnitude=-9999.0)


# "Remove own damage dealt +N% ... from self" (세숭 궁 시 방어버프 소모) — 이건 named 스택이 아니라
# BUFF(stat=주는딜)이라 스택 제거로는 안 지워진다. 아래 일반 _b_stack_remove가 버프 설명을 통째로
# 스택명으로 먹는 걸 막기 위해 먼저 매칭 → stat 기준 자기 버프 제거 효과로 변환.
@_leaf(rf"^[Rr]emove (?:own )?damage dealt \+{_NUM}%(?: for {_NUM} {_TRN})?(?:, up to {_NUM} {_STK})?,? from (self)\.?$")
def _b_remove_dmg_dealt(m):
    return Effect(BUFF, m.group(0), target="self", stat=STAT_DMG_DEALT,
                  magnitude=0.0, condition="remove_stat_buff")


@_leaf(r"^[Rr]emove (.+?) from (self|locked target\(s\)|locked target|target.*?)\.?$")
def _b_stack_remove(m):
    # "Remove X from self/target" clears all stacks of X (magnitude sentinel -9999)
    return Effect(STACK, m.group(0), target=_target(m.group(2)),
                  stack_name=_stk(m.group(1)), magnitude=-9999.0)


# "Remove X from <Name>." — 부여받은 아군의 트리거가 부여자(이름) 쪽 중첩을 지운다(와그 파2 '와그의 【소포】 제거').
# 이름 대상은 _target 이 grantor 로 푼다. 위 self/target 문형이 먼저 매칭된다.
@_leaf(r"^[Rr]emove (.+?) from ([A-Z][A-Za-z.]*(?: [A-Z][A-Za-z.]*)*)\.?$")
def _b_stack_remove_named(m):
    return Effect(STACK, m.group(0), target=_target(m.group(2)),
                  stack_name=_stk(m.group(1)), magnitude=-9999.0)


# "X: Up to N stacks." — 스택 정의 줄(상한만, 지속 없음). 와그 【우편】·【소포】 최대 12중첩.
@_leaf(rf"^([A-Z][\w' -]*?): Up to {_NUM} {_STK}\.?$")
def _b_stack_cap_line(m):
    return Effect(STACK, m.group(0), target="self", stack_name=_stk(m.group(1)), magnitude=0.0,
                  max_stacks=int(_f(m.group(2))), condition=f"stack_cap:{_stk(m.group(1))}")


@_leaf(rf"^(.+?) lasts for {_NUM} turns?, up to {_NUM} stacks?\.?$")
def _b_stack_def(m):
    # stack lifetime/cap definition (no buff): just fixes the cap so build-up isn't clamped
    return Effect(STACK, m.group(0), target="self", stack_name=_stk(m.group(1)), magnitude=0.0,
                  max_stacks=int(_f(m.group(3))), duration=int(_f(m.group(2))),
                  condition=f"stack_cap:{_stk(m.group(1))}")


@_leaf(r"^[Tt]ransform (.+?) into (.+?)\.?$")
def _b_transform(m):
    return Effect(TRANSFORM, m.group(0), target="self",
                  stack_name=_stk(m.group(1)), into_stack=_stk(m.group(2)))


# "Switch to X." (코드XY 파2 코드X/코드Y) — 자세 전환: 같은 스킬의 다른 'Switch to' 상태를 지우고 X 1중첩(영구)을 얻는다.
# 원본 트리 = 508(다른 상태 제거) + 802(X 부여). 지울 상태 목록은 parse_skill_level 이 같은 스킬 안의 전환 대상들로 채운다
# (condition "switch_from:A|B"). 해석 10446-P1-code-switch.
SWITCH_COND = "switch_from:"


@_leaf(r"^[Ss]witch to ([A-Z][\w' :·-]+?)\.?$")
def _b_switch(m):
    return Effect(STACK, m.group(0), target="self", stack_name=_stk(m.group(1)),
                  magnitude=1.0, max_stacks=1, condition=SWITCH_COND)


@_leaf(rf"^[Gg]ain ([A-Z][\w' :·-]+?)(?: for {_NUM} {_TRN})?\.?$")
def _b_gain_status(m):
    # bare "gain X" (no count) -> 1 stack of named status (binary marker).
    # "Gain X for N turns." (하쿠이 위용 4턴) = N턴 지속 상태 — 지속을 이름째 잡으면 _stk 가 지워 영구가 된다.
    return Effect(STACK, m.group(0), target="self",
                  stack_name=_stk(m.group(1)), magnitude=1.0, max_stacks=1,
                  duration=_opt_dur(m, 2))


@_leaf(rf"^ATK -{_NUM}% for all enemies for {_NUM} turn\(s\)(?:, up to {_NUM} stack\(s\))?\.?$")
def _b_enemy_atk_down(m):
    return Effect(DEBUFF, m.group(0), target="all_enemies", stat=STAT_ATK,
                  magnitude=-_f(m.group(1)), duration=int(m.group(2)),
                  max_stacks=int(m.group(3)) if m.group(3) else 1)


@_leaf(rf"^When locked target\(s\) is/are with (.+?), own damage dealt \+{_NUM}%\.?$")
def _b_cond_dmg(m):
    # +Y% damage dealt while the attack target holds status X
    return Effect(COND_DMG, m.group(0), target="self",
                  stack_name=_stk(m.group(1)), magnitude=_f(m.group(2)))


@_leaf(r"^Sigil Passive.*:?$")
def _b_marker(m):
    return Effect(MARKER, m.group(0), stat="section")


@_leaf(r"^Will not trigger if .+$")
def _b_caveat_marker(m):
    # 오렘 "단, 피격 후 배리어가 사라지면 발동되지 않음" — 더미 모드에선 베리어가 소모되지 않아 무의미
    return Effect(MARKER, m.group(0))


@_leaf(r"^([A-Z][A-Za-z'\"’: .-]{1,38}):$")
def _b_stackdef(m):
    # stack-definition header ("Battle Spirit:") — keep the name so parse_skill_level can
    # attach the following per-stack body line ("EX Skill effect +6%, up to 9 stack(s)").
    return Effect(MARKER, m.group(0), stat="stack_def", stack_name=_stk(m.group(1)))


# ---- targeting vocabulary ----------------------------------------------

def _target(text: str) -> str:
    """Map a natural-language target phrase to a canonical token."""
    # drop trailing clauses that leak into a greedy target capture
    raw = re.split(r",? (?:each turn )?for \d+ turn", text)[0]
    raw = raw.split(" the same number of times")[0]
    raw = raw.split(" and own ")[0].split(", and ")[0]
    t = raw.strip().lower().strip('."” ')
    if "positions" in t and "enem" in t:
        return "all_enemies"
    if "position" in t and "enem" in t:
        return "target"
    if "all enemies" in t:
        return "all_enemies"
    if "leftmost and rightmost" in t and "enem" in t:   # 욱영: 적군 가장 왼쪽·오른쪽
        return "edge_enemies"
    if t == "random enemy target(s)":   # 클라우스 '적군 랜덤 목표물' — 살아 있는 적 중 무작위 1명
        return "random_enemy"
    if t == "that random enemy":         # 바로 앞 절이 고른 그 적("…, who then gains …" — _split_clauses 가 만든다)
        return "random_enemy_same"
    if t in ("target", "target(s)", "the target", "locked target", "locked target(s)",
             "random target", "random target(s)", "a random enemy target",
             "random enemy target"):
        return "target"
    if "lowest hp" in t:
        return "ally_lowest_hp"
    # class/element-filtered buddies (전사/방해/보조/치료/수호 · 속성)
    for word in ("fighter", "vandal", "support", "healer", "tank",
                 "fire", "water", "wood", "light", "dark"):
        if f"{word} buddies" in t:
            return f"allies_{word}"
    if "adjacent" in t and ("buddies" in t or "buddy" in t):   # 욱영: 인접 동료(슬롯 ±1)
        return "adjacent"
    if "buddies" in t:
        return "allies"
    if "allies" in t:                 # "all allies" / "all of own allies" (룬 힐·베리어)
        return "allies"
    # "self and <named grantor>" (다라완 파2: 방어한 아군 자신 + 다라완 둘 다에게)
    if re.match(r"^self and [A-Z][A-Za-z. ]+$", raw.strip()):
        return "self_and_grantor"
    if "self" in t or t in ("themselves", "themself", "itself"):
        return "self"
    # a named character (e.g. "Haniya", "Famido", "Jet Black", "Capt. Locke") = the
    # effect owner / grantor. 단어 1개~여러 개 영문명(공백 구분) 모두 인식.
    if re.match(r"^[A-Z][A-Za-z.]*(?: [A-Z][A-Za-z.]*)*$", text.strip()):
        return "grantor"
    return f"raw:{text.strip()}"


# 기리안 도장: "Revive a random Buddy and heal N% of his HP." 가 문장 분리되며 앞 절만 남는다.
# 부활은 더미전(아군 사망 없음)에서 의미 없어 no-op. 아래 _b_bare_status보다 먼저 잡지 않으면
# 상태이상 이름으로 오인돼 'Revive a random Buddy' 유령 스택이 생기고 로그에도 노출된다.
@_leaf(r"^Revive a random Buddy$")
def _b_revive_marker(m):
    return Effect(MARKER, m.group(0))


# 무명 필살: "Take real damage N% of own current HP" — 자해(실제 데미지). 엔진이 caster.hp를
# 직접 깎는다(배리어 흡수·받뎀 배율 우회, 1 하한) → 저체력 게이트(HP≦75/50/30%)를 여는 수단.
@_leaf(rf"^Take real damage {_NUM}% of own current HP\.?$")
def _b_self_damage(m):
    return Effect(SELF_DAMAGE, m.group(0), target="self", magnitude=_f(m.group(1)))


# 무명 파1: "For each stack of Fearless on self, Mumei's damage taken +7%" — 자기 스택 1중첩당
# 자기 받뎀 +N%. per_stack cond_buff로 심고(캡은 +N 스택 op가 등록) incoming_mult가 합산한다.
@_leaf(rf"^For each stack of (.+?) on self, (?:[Oo]wn |[A-Z][\w']+'s )?damage taken \+{_NUM}%\.?$")
def _b_per_stack_dmg_taken(m):
    return Effect(BUFF, m.group(0), target="self", stat=STAT_DMG_TAKEN,
                  magnitude=_f(m.group(2)), condition=f"per_stack:{_stk(m.group(1))}")


# 무명 파4: "upon dealing damage, heal own HP by N% of the damage" — 흡혈. _OWN_HP가 HP 게이트를
# self_hp_op/val로 붙이고, 엔진 _record_hit이 직접 hit마다 dmg×N%를 자힐한다(DoT 틱 제외).
# 적월의 코드B 필살·파4: "... of the damage for N turn(s)" = 시한부 흡혈률 버프(STAT_LIFESTEAL).
# 게임은 흡혈을 유닛 속성 하나(TBonusProperty.LifeStealRate)로 합산하므로 버프 합산으로 모델링한다.
@_leaf(rf"^[Uu]pon dealing damage, heal own HP by {_NUM}% of the damage(?:,? for {_NUM} {_TRN})?\.?$")
def _b_lifesteal(m):
    if m.group(2):
        return Effect(BUFF, m.group(0), target="self", stat=STAT_LIFESTEAL,
                      magnitude=_f(m.group(1)), duration=int(_f(m.group(2))))
    return Effect(LIFESTEAL, m.group(0), target="self", magnitude=_f(m.group(1)))


# 기리안 도장: "Revive a random Buddy and heal N% of his HP" — 사망한 랜덤 아군 1명을 최대HP N%로
# 되살린다. 감싸는 "On EX Skill, there is a(n) X% chance to trigger: …"는 _TRIGGER_PATTERNS가
# on_ex 확률 구독으로 만들고, 이 본문이 REVIVE 효과가 된다(확률 게이트는 구독이 담당).
@_leaf(rf"^Revive a random Buddy and heal {_NUM}% of (?:his|their|its) HP\.?$")
def _b_revive(m):
    return Effect(REVIVE, m.group(0), target="ally", magnitude=_f(m.group(1)))


# 마타야 반격 자세(Jigotai): "Enter <Stance> for N turn(s)" = self 1-스택 상태 진입.
# "Enter Defense (...)"(다라완)는 위(465/472)에서 먼저 잡히므로 여기 오지 않는다. 아래
# _b_bare_status catch-all이 "Enter Jigotai"를 스택명째로 먹기 전에 잡아 접두를 벗긴다.
@_leaf(rf"^Enter ([A-Z][\w' ·-]+?)(?: for {_NUM} {_TRN})?\.?$")
def _b_enter_status(m):
    return Effect(STACK, m.group(0), target="self", stack_name=_stk(m.group(1)),
                  magnitude=1.0, max_stacks=1, duration=_opt_dur(m, 2))


# "Cancel <Stance> on self" = 자기 스택 전량 제거(마타야 반격 자세 해제 → 턴당 1회 반격).
# 아래 catch-all이 "Cancel Jigotai on self"를 상태 이름으로 오인하기 전에 잡는다.
@_leaf(r"^Cancel (.+?) on self\.?$")
def _b_cancel_status(m):
    return Effect(STACK, m.group(0), target="self", stack_name=_stk(m.group(1)), magnitude=-9999.0)


# registered LAST: a bare status name like "Afterglow" / "Afterglow for 2 turn(s)"
# (used after a "Grant all of own Buddies <status>" prefix). Pure-word phrases only
# -> lines with %, +, digits, ':' etc. never reach here.
@_leaf(rf"^([A-Z][\w' ·-]+?)(?: for {_NUM} {_TRN})?\.?$")
def _b_bare_status(m):
    return Effect(STACK, m.group(0), target="self", stack_name=_stk(m.group(1)),
                  magnitude=1.0, max_stacks=1, duration=_opt_dur(m, 2))


# ---- top-level parse ----------------------------------------------------

_CLAUSE_SUBJ = (r"(?:[Oo]wn|[Aa]ll|[Tt]arget|[Ss]elf|[Gg]ain|[Hh]eal|[Gg]rant"
                r"|[Rr]emove|[Cc]ancel|[Dd]eal|[Tt]here|[Ee]xcept|damage|Healing|HoT)\b")
_CLAUSE_AND = re.compile(rf",? and (?={_CLAUSE_SUBJ})")


# 부활+힐은 한 문장이 한 효과다("Revive a random Buddy and heal N% of his HP"). ' and heal'에서
# 쪼개지면 부활 대상과 힐 대상이 따로 놀아 무의미해지므로 통짜로 유지한다.
_REVIVE_ATOMIC = re.compile(r"^Revive a random Buddy and heal \d")


# 뒤 절의 대상이 앞 절에 기대는 문장(클라우스 파2·파5) — 절마다 대상을 풀어 써서 나눈다: (문형, 앞 절, 뒤 절)
_SHARED_SUBJECT = (
    # "Deal damage … to random enemy target(s), who then gains/gain N stack of X" — 피해를 입은 바로 그 적에게 부여
    (re.compile(rf"^([Dd]eal damage .+? to random enemy target\(s\)), who then (gains/gain {_NUM} {_STK} of .+)$"),
     r"\1", r"That random enemy \2"),
    # "Adjacent Buddies' …, and gain N stack of X each" — 버프를 받은 인접 동료 각자에게 부여
    (re.compile(rf"^(Adjacent Buddies)' (.+?), and gain ({_NUM} {_STK} of .+?) each\.?$"),
     r"\1' \2", r"\1 gain \3"),
    # "Remove X and Y from all of own Buddies and all enemies" — 양쪽 진영 모두에서 제거
    (re.compile(r"^([Rr]emove .+? from) (all of own Buddies) and (all enemies)\.?$"), r"\1 \2", r"\1 \3"),
)


def _split_clauses(text: str) -> list[str]:
    """Split a compound effect on ' and ' / ', and ' that begins a NEW effect clause
    (subject word follows). Avoids 'Positions 1, 3, and 5' (digit after 'and' = no
    subject) and 'of own base ATK' (no 'and' boundary)."""
    if _REVIVE_ATOMIC.match(text.strip()):
        return [text.strip()]
    for rx, first, second in _SHARED_SUBJECT:
        m = rx.match(text.strip())
        if m:
            return [m.expand(first), m.expand(second)]
    parts = _CLAUSE_AND.split(text)
    return [p.strip() for p in parts if p.strip()]


_PER_STACK = re.compile(
    r"^(.+?): Own Basic Attack damage dealt \+(\d+(?:\.\d+)?)% for (\d+) turn\(s\), up to (\d+) stack\(s\)\.?$")

# 접미형 "deal damage X% … to target(s) N times." (하쿠이 파2 '두 번') — 독립 타격 N개로 편다(해석 10444-P1-two-hits).
# 한 줄 전체가 "And attack N times, each dealing …"인 _MULTI_HIT(코드B)와 같은 처리를 절(게이트 본문) 단위로 한다.
_TIMES_SUFFIX = re.compile(r"^([Dd]eal damage .+?) (\d+) times\.?$")


def _parse_times(clause: str) -> list[Effect]:
    """한 절을 파싱한다. 끝이 '… N times.'인 피해 절이면 같은 DAMAGE N개(타격당 효과가 따로 붙는 독립 hit)."""
    tm = _TIMES_SUFFIX.match(clause.strip())
    if tm:
        hits = [parse_line(tm.group(1) + ".") for _ in range(int(tm.group(2)))]
        if hits and all(h.kind == DAMAGE for h in hits):
            for h in hits:
                h.raw = clause.strip()
            return hits
    return [parse_line(clause)]


def parse_line(line: str) -> Effect:
    """Parse a single resolved description line into an Effect (recursive)."""
    line = line.strip()
    # "gain: <effect>" — self-grant of a (usually temporary) trigger/buff. Strip and parse body.
    if line[:6].lower() == "gain: ":
        inner = parse_line(line[6:])
        if inner.parsed:
            inner.raw = line
            return inner
    # bare "trigger: <effect>" leftover (split artifact) — strip and parse the body
    if line[:9].lower() == "trigger: ":
        inner = parse_line(line[9:])
        if inner.parsed:
            inner.raw = line
            return inner
    # named-stack definition: "「Stack」: Own Basic Attack damage dealt +N% for M turn(s), up to K stack(s)."
    # -> each stack confers basic-eff +N% (per-stack), and fixes the stack's cap to K.
    psm = _PER_STACK.match(line)
    if psm:
        # "for N turn(s)" = 각 중첩의 개별 수명(골든 열화질보). 엔진이 stack_dur로 등록해
        # 이후 gain을 타이머 스택으로 만든다(최대치서 gain 시 개별 갱신·오래된 것 밀어냄).
        return Effect(BUFF, line, target="self", stat=STAT_BASIC_DMG_DEALT,
                      magnitude=_f(psm.group(2)), duration=int(psm.group(3)),
                      max_stacks=int(psm.group(4)),
                      condition=f"per_stack:{_stk(psm.group(1))}")
    # team-element-count gate: ≥N of an element -> all allies get +X% damage dealt
    tem = _TEAM_ELEM_DMG.match(line)
    if tem:
        return Effect(BUFF, line, target="allies", stat=STAT_DMG_DEALT,
                      magnitude=_f(tem.group(3)),
                      condition=f"team_elem:{tem.group(1).lower()}:{int(_f(tem.group(2)))}")
    tgm2 = _TELEM_GATE.match(line)
    if tgm2:
        body = tgm2.group(3)
        inner = parse_line(body[:1].upper() + body[1:])
        if inner.parsed:
            return Effect(TRIGGER, line, condition=f"team_elem_gate:{tgm2.group(1).lower()}:{tgm2.group(2)}",
                          sub_effects=[inner])
    tkg = _TKIND_GATE.match(line)
    if tkg:
        body = tkg.group(3)
        inner = parse_line(body[:1].upper() + body[1:])
        if inner.parsed:
            return Effect(TRIGGER, line, condition=f"team_kind_gate:{tkg.group(1).lower()}:{tkg.group(2)}",
                          sub_effects=[inner])
    xgm = _EXCEPT_SELF_GAIN.match(line)
    if xgm:
        inner = parse_line(xgm.group(1))
        if inner.kind == STACK:
            inner.target, inner.raw = "other_allies", line
            return inner
    # "Grant all of own Buddies: <sub>" — delegate sub-effect to allies
    grm = _GRANT.match(line)
    if grm and grm.group(1):
        # delegated body may start lowercase mid-sentence ("when attacked,...");
        # capitalize so trigger patterns match. Only treat as a grant if it parses.
        body = grm.group(1)
        inner = parse_line(body[:1].upper() + body[1:])
        if inner.parsed:
            gt = "adjacent" if "adjacent buddies" in line.lower() else "allies"   # 욱영 협동체포
            return Effect(TRIGGER, line, condition="grant_allies", target=gt,
                          sub_effects=[inner])
    # "At the start of battle, <sub>" (non-trigger form, e.g. gain stacks)
    if line.startswith("At the start of battle, ") and "trigger:" not in line:
        inner = parse_line(line[len("At the start of battle, "):])
        if inner.parsed:
            return Effect(TRIGGER, line, condition="on_battle_start", sub_effects=[inner])
    # team-coordination (다양수이): "Except self, when all of own [role] Buddies use [action], ..."
    aam = _ALL_ACTED.match(line)
    if aam:
        role = (aam.group(1) or "").strip() or "any"
        action = "basic" if "Basic Attack" in line else "ex"
        chance = float(aam.group(2)) if aam.group(2) else 100.0
        body = aam.group(3)
        # the body refers to 다양수이 by name = the caster (self): normalize so leaves match
        body = re.sub(r"^[A-Z][a-zA-Z]+'s ", "Own ", body)
        body = re.sub(r"^[A-Z][a-zA-Z]+ gains ", "Gain 1 stack of ", body)
        inner = parse_line(body[:1].upper() + body[1:])
        if inner.parsed:
            if role == "any" and inner.kind == STACK and inner.stack_name in ALL_ACTED_AS_GRANT:
                # 부여형: 아군 각자의 행동 1회 = 본문 1회 (ALL_ACTED_AS_GRANT 주석). raw 에 'Except self' 를 남겨야
                # 엔진 grant_allies 가 부여자 자신을 뺀다 — 빠지면 하쿠이 자기 필살도 기원 +1(이론 10444-T05 함정).
                event = "on_basic_attack" if action == "basic" else "on_ex"
                per_ally = Effect(TRIGGER, line, condition=event, chance=chance, sub_effects=[inner])
                return Effect(TRIGGER, line, condition="grant_allies", target="allies",
                              sub_effects=[per_ally])
            return Effect(TRIGGER, line, condition=f"all_acted:{role}:{action}",
                          chance=chance, sub_effects=[inner])
        return Effect(MARKER, line)
    # target-HP gated (카라트): "When locked target HP < 25%, BODY" / "when hitting target HP ≧ 50%, BODY"
    thm = _THP.match(line) or _HIT_HP.match(line)
    if thm:
        op = "lt" if thm.group(1) in ("<",) else "ge"
        val = float(thm.group(2))
        inner = parse_line(thm.group(3)[:1].upper() + thm.group(3)[1:])
        if inner.parsed:
            # a static "own damage dealt +Y%" -> conditional 주는딜 active while the HP gate holds
            if inner.kind == BUFF and inner.stat == STAT_DMG_DEALT and inner.target == "self":
                return Effect(COND_DMG, line, target="self", magnitude=inner.magnitude,
                              target_hp_op=op, target_hp_val=val)
            _apply_hp_gate(inner, op, val)        # gate every leaf (trigger subs / direct hits)
            return inner
        return Effect(MARKER, line)
    # own-HP gated (몽규 연쇄 구원·한번에 클리어): "When own HP ≧/≦ N%, BODY"
    ohm = _OWN_HP.match(line)
    if ohm:
        op = _HP_OPS.get(ohm.group(1), "ge")
        val = float(ohm.group(2))
        inner = parse_line(ohm.group(3)[:1].upper() + ohm.group(3)[1:])
        if inner.parsed:
            if inner.kind == TRIGGER:
                # gate the trigger on the granted unit's LIVE HP% at fire time (연쇄 구원):
                # correct in every mode — trivially true at full HP, meaningful once the ally
                # has taken damage (enemyHits/incomingHpPct 시나리오).
                inner.self_hp_op, inner.self_hp_val = op, val
                inner.raw = line
                return inner
            if inner.kind == LIFESTEAL:            # 무명 파4: HP≦30% 흡혈 — hit마다 라이브 게이트
                inner.self_hp_op, inner.self_hp_val = op, val
                inner.raw = line
                return inner
            # ≧ static self-buff (몽규 파4 인접 HP≧ 주는딜 · 적월의 코드B 파4 HP≧90% ATK): 라이브 HP 조건버프.
            # 예전엔 '더미 풀HP 기준 항상 참'이라 평범한 버프였으나, 흡혈·피격·자해로 HP가 오르내리므로
            # ≦ 와 같은 self_hp: 경로로 심는다 — 풀HP 시나리오 결과는 그대로.
            if op == "ge" and inner.kind == BUFF and inner.target == "self" and inner.stat \
                    and not inner.condition:
                inner.condition = f"self_hp:{op}:{val:g}"
                inner.raw = line
                return inner
            # static self-buff (한번에 클리어): ≧/= holds at the dummy-full-HP baseline → plain buff.
            if op in ("ge", "eq"):
                inner.raw = line
                return inner
            # ≦/< static self-buff (무명 파4 HP≦50% 평타뎀+30% · 몽규 파4 인접 HP≦50% 받뎀-11%):
            # 예전엔 "풀HP라 절대 안 열림"으로 MARKER(inert)였으나, 자해(무명)·피격모드로 HP가 실제로
            # 내려가므로 라이브 HP 조건버프(self_hp:)로 심는다 — 엔진 hp_cond_buffs가 매 판정 시 _hp_ok.
            if inner.kind == BUFF and inner.target == "self" and inner.stat and not inner.condition:
                inner.condition = f"self_hp:{op}:{val:g}"
                inner.raw = line
                return inner
            return Effect(MARKER, line)
        return Effect(MARKER, line)
    # stack-gated condition
    tgm = _TGATE.match(line)
    if tgm:
        subs = [parse_line(c) for c in _split_clauses(tgm.group(4))]
        # 이벤트 없는 단일 "own damage dealt +N%" = 목표물 스택 '카운트' 게이트 주는딜 (마타야
        # 득세: 파세≥3 → 주는딜+20%). 트리거 self버프로 두면 한 번 발동 후 영구 과적용되므로
        # COND_DMG로 심어 매 hit '현재 목표물의 라이브 스택 수'로 판정한다 (_TWITH 보유(≥1) 특례의
        # 카운트 버전). 파미도 전술 호령(_TWITH)과 같은 채널, 임계값만 N.
        # 단 "trigger:" 키워드가 붙은 형태(임욱잠 파4 "…≧N, trigger: own dmg +M%")는 게임이 명시한
        # '발동' 효과 → 기존 트리거 거동을 보존하고 COND_DMG로 바꾸지 않는다(마타야 득세엔 trigger: 없음).
        if tgm.group(3) is None and "trigger:" not in line.lower() and len(subs) == 1 \
                and subs[0].kind == BUFF and subs[0].stat == STAT_DMG_DEALT and subs[0].target == "self":
            return Effect(COND_DMG, line, target="self", stack_name=_stk(tgm.group(1)),
                          magnitude=subs[0].magnitude, target_count=int(tgm.group(2)))
        # "목표물 X = N일 때, 필살기/보통 공격 시, 추가 효과 '피해'"(trigger: 없음 · 본문 피해만) = 그 행동의 추가 효과 → 그 행동 판정.
        # 게이트 없는 _ON_EX_ADD/_ON_BASIC_ADD·_GATE 보통 공격 규칙과 같다(코드XY 파2 취약 게이트 = 원본 트리 510 래퍼 —
        # 해석 10446-P1-gate-ex-channel). 'trigger:' 가 붙은 형태(코드XY 파5 부여분)는 발동 그대로.
        if (tgm.group(3) in _ADDED_EVENT_ACTION and "trigger:" not in line.lower()
                and subs and all(s.kind == DAMAGE for s in subs)):
            for s in subs:
                s.force_action = _ADDED_EVENT_ACTION[tgm.group(3)]
        event = _GATE_EVENT.get(tgm.group(3)) if tgm.group(3) else "on_attack"
        return Effect(TRIGGER, line, condition=event,
                      target_stack=_stk(tgm.group(1)), target_count=int(tgm.group(2)),
                      sub_effects=subs)
    twm = _TWITH.match(line)
    if twm:
        subs = [parse_line(c) for c in _split_clauses(twm.group(3))]
        if any(s.parsed for s in subs):
            # static "own damage dealt +Y%" with NO event = per-target conditional 주는딜 (COND_DMG):
            # +Y% only when attacking a target holding the status. As a triggered self-buff it would
            # over-apply to every target once fired. 파미도 전술 호령.
            if twm.group(2) is None and len(subs) == 1 and subs[0].kind == BUFF \
                    and subs[0].stat == STAT_DMG_DEALT and subs[0].target == "self":
                return Effect(COND_DMG, line, target="self",
                              stack_name=_stk(twm.group(1)), magnitude=subs[0].magnitude)
            event = _GATE_EVENT.get(twm.group(2)) if twm.group(2) else "on_attack"
            return Effect(TRIGGER, line, condition=event,
                          target_stack=_stk(twm.group(1)), target_count=1, sub_effects=subs)
    pm = _POISON_HIT.match(line)              # 최유희: 평타가 중독(DoT) 대상 적중 시 추가딜
    if pm:
        subs = [parse_line(c) for c in _split_clauses(pm.group(2))]
        if any(s.parsed for s in subs):
            return Effect(TRIGGER, line, condition="on_basic_attack", chance=_f(pm.group(1)),
                          target_stack="Poisoned", target_count=1, sub_effects=subs)
    phm = _POISON_HIT_ON.match(line)          # 말폰 파5: 공격이 적중한 목표물이 중독(DoT) 보유 시
    if phm:
        subs = [parse_line(c) for c in _split_clauses(phm.group(3))]
        if any(s.parsed for s in subs):
            return Effect(TRIGGER, line, condition=_POISON_HIT_EVENT[phm.group(1)],
                          chance=_f(phm.group(2)) if phm.group(2) else 100.0,
                          target_stack="Poisoned", target_count=1, need_hit=True, sub_effects=subs)
    dcm = _DEFEND_COUNTER.match(line)         # 최유희: 평타 피격 시 확률 도트 (방어마다 1회 무장)
    if dcm:
        body = dcm.group(2)
        inner = parse_line(body[:1].upper() + body[1:])
        if inner.parsed:
            return Effect(TRIGGER, line, condition="on_take_basic", chance=_f(dcm.group(1)),
                          once=True, sub_effects=[inner])
    ecm = _ECOUNT.match(line)
    if ecm:
        op = {"≧": "ge", ">=": "ge", "≦": "le", "<=": "le", "=": "eq"}[ecm.group(1)]
        body = ecm.group(3)
        inner = parse_line(body[:1].upper() + body[1:])
        if inner.parsed:
            return Effect(TRIGGER, line, condition=f"enemy_gate:{op}:{ecm.group(2)}", sub_effects=[inner])
    ttm = _ON_EVT_REP_TEAM.match(line)
    if ttm:
        subs = [parse_line(c) for c in _split_clauses(ttm.group(3))]
        if any(s.parsed for s in subs):
            return Effect(TRIGGER, line, condition=_REP_TEAM_EVENT[ttm.group(1)],
                          repeat_stack=f"team:{_stk(ttm.group(2))}", sub_effects=subs)
    erm = _ON_ACT_REP_OWN.match(line)
    if erm:
        inner = parse_line(erm.group(2)[:1].upper() + erm.group(2)[1:] + ".")
        if inner.parsed and inner.kind == DAMAGE:
            ex = erm.group(1) == "EX Skill"
            inner.force_action = "ex" if ex else "basic"
            # 구독 단위 반복(repeat_stack 'own:') — 발동 순서상 같은 행동의 다른 추가 피해와 함께 먼저 처리된다(_fire_attack 1패스)
            return Effect(TRIGGER, line, condition="on_ex" if ex else "on_basic_attack",
                          repeat_stack=f"own:{_stk(erm.group(3))}", sub_effects=[inner])
    for rx, src in ((_REP_OWN, "own"), (_REP_TGT, "target"), (_REP_BASED, "own")):
        rm = rx.match(line)
        if rm:
            subs = [parse_line(c) for c in _split_clauses(rm.group(2))]
            if any(s.parsed for s in subs):
                return Effect(TRIGGER, line, condition="repeat",
                              repeat_stack=f"{src}:{_stk(rm.group(1))}", sub_effects=subs)
    rsm = _REP_SUFFIX.match(line)
    if rsm:
        inner = parse_line(rsm.group(1))
        if inner.parsed:
            src = "own" if rsm.group(2) == "own" else "target"
            return Effect(TRIGGER, line, condition="repeat",
                          repeat_stack=f"{src}:{_stk(rsm.group(3))}", sub_effects=[inner])
    awm = _ALL_WITH.match(line)
    if awm:
        subs = [parse_line(c) for c in _split_clauses(awm.group(3))]
        if any(s.parsed for s in subs):
            event = _GATE_EVENT.get(awm.group(2)) if awm.group(2) else "on_attack"
            if "Barrier" in awm.group(1):
                # 게임 실제 동작(인게임 검증): "아군 전체가 배리어 보유 시 자신이 [X] 시 발동" =
                # 아군 전체에 부여하고, 각 아군이 자기 배리어 보유 시 [X] 발동(자기 ATK 기준).
                # 오렘 충격역류: 쿠모야마가 자기 배리어 보유 중 피격되면 쿠모야마 ATK 50%로 반격.
                inner = Effect(TRIGGER, line, condition=event, self_barrier=True, sub_effects=subs)
                return Effect(TRIGGER, line, condition="grant_allies", sub_effects=[inner])
            return Effect(TRIGGER, line, condition=event, sub_effects=subs)
    pbm = _POS_BUDDY.match(line)
    if pbm:
        inner = parse_line(pbm.group(2))
        if inner.parsed:
            inner.target = f"position_{pbm.group(1)}"
            inner.raw = line
            return inner
    esm = _EXCEPT_SELF_BUDDIES.match(line)
    if esm:
        body = esm.group(1)
        inner = parse_line(body[:1].upper() + body[1:])
        if inner.parsed and inner.target == "self":
            inner.target = "other_allies"      # 엔진 _resolve_targets 명시 분기(자신 제외 아군)
            inner.raw = line
            return inner
    abm = _ALL_BUDDIES.match(line)
    if abm:
        inner = parse_line(abm.group(1))
        if inner.parsed:
            inner.target = "allies"
            inner.raw = line
            return inner
    rpm = _REPEAT.match(line)
    if rpm:
        subs = [parse_line(c) for c in _split_clauses(rpm.group(2))]
        return Effect(TRIGGER, line, condition="on_ex",
                      repeat_stack=_stk(rpm.group(1)), sub_effects=subs)
    wom = _WITH_OR.match(line)
    if wom:
        subs = [parse_line(c) for c in _split_clauses(wom.group(4))]
        event = _GATE_EVENT.get(wom.group(3)) if wom.group(3) else "on_attack"
        # OR-gate over two stacks encoded as "A|B"
        return Effect(TRIGGER, line, condition=event,
                      stack_name=f"{_stk(wom.group(1))}|{_stk(wom.group(2))}",
                      max_stacks=1, sub_effects=subs)
    wnm = _WITH_ONE.match(line)
    if wnm:
        body = wnm.group(2)
        inner = parse_line(body[:1].upper() + body[1:])
        if inner.parsed and inner.kind in (BUFF, DEBUFF):
            # conditional self-buff: active while the named stack is held
            inner.condition = f"while:{_stk(wnm.group(1))}"
            inner.raw = line
            return inner
    gm = _GATE.match(line)
    if gm:
        subs = [eff for c in _split_clauses(gm.group(5)) for eff in _parse_times(c)]
        # 게이트형 "…≧N, on Basic Attack, deal damage …"(trigger: 없음 · 확률 없음 · 본문 피해만) = 보통 공격의 추가 효과
        # → 보통 공격 판정(평타뎀 채널). 게이트 없는 _ON_BASIC_ADD 와 같은 규칙이다(하쿠이 파2·도장 패시브 —
        # 해석 10444-dmg-basic-judged). 무명 불굴 게이트 두 줄도 같은 모양(이미 BASIC_JUDGED_ON_BASIC 로 평타 — 결과 같음).
        if (gm.group(3) == "on Basic Attack" and gm.group(4) is None and "trigger:" not in line.lower()
                and subs and all(s.kind == DAMAGE for s in subs)):
            for s in subs:
                s.force_action = "basic"
        event = _GATE_EVENT.get(gm.group(3)) if gm.group(3) else None
        exact = line[gm.end(1):gm.start(2)].strip() == "="
        # "When own X = N stack(s), every M turn(s), trigger: Y" — 시간 트리거 본문은 게이트를 그 구독에 싣는다
        # (발동 때마다 X 중첩을 본다). 설치 시점 한 번만 보는 무이벤트 게이트로 두면 전투 중 얻은 X 에 반응하지 못한다.
        if (event is None and gm.group(4) is None and len(subs) == 1 and subs[0].kind == TRIGGER
                and subs[0].condition in _TIME_GATE_EVENTS and not subs[0].stack_name):
            timed = subs[0]
            timed.stack_name, timed.max_stacks = _stk(gm.group(1)), int(gm.group(2))
            timed.gate_eq = exact
            return timed
        # event-gates fire on that event while the stack threshold holds;
        # event-less gates fall back to a check-when-met condition.
        cond = event if event else f"{gm.group(1)}>={gm.group(2)}"
        return Effect(TRIGGER, line, condition=cond,
                      stack_name=_stk(gm.group(1)), max_stacks=int(gm.group(2)),
                      chance=float(gm.group(4)) if gm.group(4) else 100.0,
                      # 이벤트 게이트의 "= N" 은 정확히 N중첩(클라우스 【선물 룰렛】 1·2·3·4중첩마다 다른 버프)
                      gate_eq=bool(event) and exact,
                      sub_effects=subs)
    # "On Basic Attack, deal damage ..." WITHOUT a "trigger:" keyword = an ADDED part
    # of the basic attack (세엔 "보통공격 시 추가 데미지"), judged as 보통공격 (평타뎀,
    # not 발동효과). 멍's "On Basic Attack, trigger: Deal..." keeps the trigger (발동) path.
    obm = _ON_BASIC_ADD.match(line)
    if obm:
        inner = parse_line(obm.group(1)[:1].upper() + obm.group(1)[1:])
        if inner.parsed and inner.kind == DAMAGE:
            inner.force_action = "basic"
            win = _trig_window(obm.group(1))   # "for N turns" = 부여된 리스너 활성 창(던컨·세엔)
            return Effect(TRIGGER, line, condition="on_basic_attack", sub_effects=[inner],
                          duration=win if win else -1)
    oem = _ON_EX_ADD.match(line)
    if oem:
        inner = parse_line(oem.group(1)[:1].upper() + oem.group(1)[1:])
        if inner.parsed and inner.kind == DAMAGE:
            inner.force_action = "ex"
            win = _trig_window(oem.group(1))
            return Effect(TRIGGER, line, condition="on_ex", sub_effects=[inner],
                          duration=win if win else -1)
    # trigger prefixes (also try a capitalized line so lowercase split artifacts like
    # "when defending,..." / "when taking an action,..." still match the prefix list)
    cap = line[:1].upper() + line[1:]
    for pat, cond, spec in _TRIGGER_PATTERNS:
        m = pat.match(line) or (cap != line and pat.match(cap))
        if m:
            g = m.groups()
            chance, param, pos = 100.0, 0, 0
            if spec == "chance":
                chance = float(g[0])
            elif spec == "param":
                param = int(float(g[0]))
            elif spec == "pos":
                pos, param = int(g[0]), int(g[1])
            subs = [parse_line(c) for c in _split_clauses(g[-1])]
            # "N% chance to awaken X or Y" rolls EACH dog independently -> push the
            # chance onto the awaken effect and let the trigger always fire
            if spec == "chance" and len(subs) == 1 and subs[0].awaken_with:
                subs[0].chance = chance
                chance = 100.0
            # DAMAGE-only body with a trailing "for N turns" = the granted listener's active
            # window (멍 필살·골든 등 순간딜 트리거). 버프 바디는 그 버프가 지속시간을 가지므로 제외.
            win = _trig_window(g[-1]) if subs and all(s.kind == DAMAGE for s in subs) else 0
            return Effect(TRIGGER, line, condition=cond, chance=chance,
                          trigger_param=param, trigger_pos=pos, sub_effects=subs,
                          duration=win if win else -1,
                          per_turn="(only once per turn)" in g[-1].lower())
    # leaf actions
    for pat, build in _LEAF_BUILDERS:
        m = pat.match(line)
        if m:
            return build(m)
    return Effect(UNPARSED, line)


_POS_GRANT_HEADER = re.compile(rf"^Grant Buddy in Position \d+ for \d+ {_TRN}:$")


def _fold_stance_block(out: list[Effect]) -> list[Effect]:
    """방어 자세 블록(마타야 반격 자세/Jigotai)을 하나의 스탠스로 엮는다.

    게임 텍스트 형태:
        When defending, trigger: Enter <Stance> for N turn(s).   (on_defend 트리거)
        <Stance>:                                                 (stack_def 헤더)
        Gain Taunt.                                               (CC 조롱)
        When attacked, trigger: <반격 데미지>                     (on_attacked)
        When attacked, trigger: <스택 부여>
        When attacked, trigger: Cancel <Stance> on self.          (자세 해제)

    이 블록은 자세 보유 중에만 유효하므로, 평평하게 두면 조롱이 상시화되고 반격이 방어와
    무관하게 매 피격마다 터진다. 그래서:
      · on_defend 트리거가 [자세 스택(N턴) + 조롱(N턴)]을 부여하고
      · 블록의 on_attacked 반격은 자세 스택 보유를 게이트(gate_stack)로 걸며
      · 'Cancel <Stance>' 절이 자세 스택을 제거 → 턴당 1회 반격.
    on_defend 'Enter X' + 'X:' 조합이 없는 다른 캐릭터엔 무해(no-op)하다."""
    stance = defend_trig = None
    for e in out:
        if e.kind == TRIGGER and e.condition == "on_defend":
            for s in e.sub_effects:
                if s.kind == STACK and s.magnitude > 0 and s.stack_name and s.duration:
                    stance, defend_trig = s.stack_name, e
                    break
        if stance:
            break
    if not stance:
        return out
    mk_idx = next((i for i, e in enumerate(out)
                   if e.kind == MARKER and e.stat == "stack_def" and e.stack_name == stance), None)
    if mk_idx is None:
        return out
    stance_dur = next((s.duration for s in defend_trig.sub_effects
                       if s.kind == STACK and s.stack_name == stance), 1)
    extra_grants, kept = [], []
    for e in out[mk_idx + 1:]:
        if e.kind == CC and e.stat == "taunt":
            e.duration = e.duration or stance_dur
            extra_grants.append(e)                       # 자세 진입 시 조롱 부여
        elif e.kind == TRIGGER and e.condition in ("on_attacked", "on_take_basic"):
            e.stack_name, e.max_stacks = stance, 1       # 자세 보유 중에만 반격
            # 자세 해제 트리거(스탠스 스택 제거)엔 조롱 해제도 함께 — 한 대 맞고 자세가 꺼지면
            # 그 안의 도발(조롱)도 같이 꺼져야 남은 피격이 더 이상 강제 집중되지 않는다.
            if any(s.kind == STACK and s.magnitude <= -9000 and s.stack_name == stance
                   for s in e.sub_effects):
                e.sub_effects.append(Effect(CC, "Cancel Taunt", target="self", stat="untaunt"))
            kept.append(e)
    defend_trig.sub_effects = list(defend_trig.sub_effects) + extra_grants
    return out[:mk_idx] + kept


_ENTER_STATE = re.compile(r"^[Ee]nter ([A-Z][\w' ·-]+?)\.?$")


def _fold_state_block(out: list[Effect]) -> list[Effect]:
    """스택 게이트 상태 블록(적월의 코드B 수확자/Reaper)을 엮는다.

    게임 텍스트 형태:
        When defending, trigger: Gain 1 stack of <X> for 2 turns.   (스택 부여)
        When own <X> = N stack(s), enter <State>.                   (상태 진입 게이트)
        <State>:                                                    (stack_def 헤더)
        On attack, trigger: ...                                     (상태 중에만 유효한 줄들)
        Own ATK +M%.

    평평하게 두면 블록 안 트리거가 상태와 무관하게 늘 발동한다. 그래서 블록 안 트리거에는 <X> ≧ N 게이트를
    걸고, 이벤트 없는 자기 버프는 <X> 보유 중에만 켜지는 조건 버프로 바꾼다. 진입 게이트 줄은 표시만 남긴다
    (상태 자체는 <X> 보유로 표현 — 따로 스택을 만들지 않는다). 이 모양이 없는 캐릭터엔 무해(no-op)하다."""
    gate_idx = state = None
    for i, e in enumerate(out):
        if e.kind == TRIGGER and e.stack_name and e.condition == f"{e.stack_name}>={e.max_stacks}" \
                and len(e.sub_effects) == 1 and _ENTER_STATE.match((e.sub_effects[0].raw or "").strip()):
            gate_idx, state = i, _ENTER_STATE.match(e.sub_effects[0].raw.strip()).group(1)
            break
    if gate_idx is None:
        return out
    gate = out[gate_idx]
    mk_idx = next((i for i, e in enumerate(out) if i > gate_idx and e.kind == MARKER
                   and e.stat == "stack_def" and e.stack_name == state), None)
    if mk_idx is None:
        return out
    for e in out[mk_idx + 1:]:
        if e.kind == TRIGGER and not e.stack_name:
            e.stack_name, e.max_stacks = gate.stack_name, gate.max_stacks
        elif e.kind == BUFF and e.target == "self" and e.stat and not e.condition:
            e.condition = f"while:{gate.stack_name}"
            e.stack_name = gate.stack_name
    out = list(out)
    out[gate_idx] = Effect(MARKER, gate.raw, stat="state_gate", stack_name=state)
    return out


# "And attack N times, each dealing damage X% of own ATK to target(s)." (코드B 황혼 연사 = 110% 2회).
# 배율 합(220%) 한 번으로 뭉치면 타격당 붙는 효과(열상)가 1회만 붙으므로 N개의 독립 타격으로 편다.
_MULTI_HIT = re.compile(r"^(?:[Aa]nd )?[Aa]ttack (\d+) times?, each dealing (damage .+)$")


def parse_skill_level(desc: str, params: dict) -> list[Effect]:
    """Resolve placeholders and parse every line of one skill level."""
    resolved = resolve_placeholders(desc, params)
    out: list[Effect] = []
    lines = [ln.strip() for ln in resolved.split("\n")]
    skip_until_blank = False
    pending_def: str | None = None        # a "StackName:" header awaiting its per-stack body
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            skip_until_blank = False
            pending_def = None
            continue
        # 멀티라인 "Grant Buddy in Position N for M turn(s):" 헤더 — 다음 빈 줄까지의 본문은
        # 그 포지션 동료 전용(방어 연계 niche)이라, 헤더가 통째로 흡수해 self 오발동을 막는다. §비고
        if skip_until_blank:
            continue
        if _POS_GRANT_HEADER.match(line):
            out.append(Effect(MARKER, line))
            skip_until_blank = True
            continue
        # split a line into sentences, but keep "This effect ..." qualifiers
        # attached to the clause they modify (e.g. "...counts as EX Skill damage")
        sentences: list[str] = []
        # "X, then deal damage Y" (욱영 평타/궁 = 목표딜 후 좌우끝 적딜) — 연쇄절을 먼저 분리해야
        # 앞 데미지의 타겟 캡처가 뒤 절을 통째로 먹지 않는다.
        for chunk in re.split(r", then (?=[Dd]eal )", line):
            # split on sentence boundaries ". " before a capital, but not after the
            # "Max." abbreviation (e.g. "Own base Max. HP +15%")
            for s in re.split(r"(?<=[)%\w])(?<!Max)\. (?=[A-Z])", chunk):
                if s.startswith("This effect") and sentences:
                    sentences[-1] = sentences[-1] + ". " + s
                else:
                    sentences.append(s)
        for s in sentences:
            mh = _MULTI_HIT.match(s)
            if mh:
                # 공격 N회 = 독립 타격 N개(같은 데미지 효과 N개). 받는 쪽 효과(열상 등)가 타격마다 따로 붙는다.
                for _ in range(int(mh.group(1))):
                    hit = parse_line("Deal " + mh.group(2))
                    hit.raw = s
                    out.append(hit)
                continue
            eff = parse_line(s)
            # "StackName:" header followed by a self-buff body -> a per-stack definition
            # (다양수이 전의: EX효과+6%×중첩, 최대 9). Each stack confers the buff's stat.
            if eff.kind == MARKER and eff.stat == "stack_def" and eff.stack_name:
                pending_def = eff.stack_name
            elif pending_def and eff.kind == BUFF and eff.target == "self" and eff.stat:
                eff.condition = f"per_stack:{pending_def}"
                eff.stack_name = pending_def
                pending_def = None
            out.append(eff)
    # 후처리: "When own X ≧ N, [효과]. On attack, remove X from self" 패턴(던컨 마도집중 등)에서
    # 제거 절이 문장 분리로 ≥N 게이트를 잃고 매 공격마다 발동(생기자마자 제거)하던 것을 교정한다.
    # 제거 트리거에 X≥N 게이트를 물리고, 같은 행동이 막 올린 스택이 자기 제거를 유발하지 않도록
    # 행동시작 스냅샷 기준(consume_gate)으로 판정한다.
    gates = {e.stack_name: e.max_stacks for e in out
             if e.kind == TRIGGER and e.stack_name
             and e.condition == f"{e.stack_name}>={e.max_stacks}"}
    if gates:
        for e in out:
            if e.kind == TRIGGER and e.condition == "on_attack" and not e.stack_name:
                rem = next((s for s in e.sub_effects if s.kind == STACK
                            and s.magnitude <= -9000 and s.stack_name in gates), None)
                if rem:
                    e.stack_name, e.max_stacks, e.consume_gate = rem.stack_name, gates[rem.stack_name], True
    # 후처리: 트리거 줄 '바로 다음'의 트리거 없는 스택 소모는 그 트리거에 속한 소모 효과다.
    # 게임 설명이 한 트리거의 효과를 두 줄로 쪼갠 형태 — 투명인간 passive1:
    #   "목표물 네온 표식 ≧3, 필살기 발동 시 120% 딜"  /  다음 줄 "네온 표식 3중첩 감소"
    # 트리거가 명시된 제거(모이루 "방어 시 ... 추격 제거")는 이미 자기 트리거를 가지므로 해당 없음.
    # 이게 없으면 소모가 패시브 상시효과로 새어 전투 시작 1회 no-op → 스택이 영원히 안 깎인다.
    absorbed: set[int] = set()
    for i in range(1, len(out)):
        eff, prev = out[i], out[i - 1]
        if (eff.kind == STACK and eff.magnitude < 0 and eff.stack_name
                and prev.kind == TRIGGER and prev.target_stack == eff.stack_name):
            prev.sub_effects.append(eff)
            absorbed.add(i)
    if absorbed:
        out = [e for i, e in enumerate(out) if i not in absorbed]
    out = _fold_stance_block(out)
    out = _fold_state_block(out)
    _link_switches(out)
    return _lift_bare_chance(out)


def _link_switches(effs: list[Effect]) -> None:
    """'Switch to X' 전환(_b_switch)들을 한 묶음으로 엮는다: 각 전환은 같은 스킬 안 다른 전환 상태를 지운다.
    전환이 하나뿐이면 지울 상태가 없다(그 상태만 얻는다)."""
    found: list[Effect] = []

    def walk(es: list[Effect]) -> None:
        for e in es:
            if e.kind == STACK and e.condition and e.condition.startswith(SWITCH_COND):
                found.append(e)
            walk(e.sub_effects)
    walk(effs)
    names = list(dict.fromkeys(e.stack_name for e in found if e.stack_name))
    for e in found:
        e.condition = SWITCH_COND + "|".join(n for n in names if n != e.stack_name)


# ", and there is a(n) N% chance to trigger: X" — 앞 절과 **같은 이벤트 안의 추가 판정**이다
# (KR "…발동 / 또 N%의 확률로 … 추가 발동"). 이벤트가 안 적혀 있어 바깥 트리거의 본문으로
# 들어오면 이벤트 없는 확률절 규칙(_TRIGGER_PATTERNS 마지막)에 걸려 on_attack 리스너로
# 심긴다. 그러면 평타 전용 효과가 **필살기에서도** 터진다(던컨 마탄 충기법·포르베어 흠뻑
# 적셔진 파티). 바깥 이벤트를 물려받은 형제 트리거로 끌어올려 임부언 순종 교육과 같은
# 모양으로 만든다 — 같은 이벤트, 자기 확률.
_BARE_CHANCE_TRIG = re.compile(r"^there is a(?:\(n\))? [\d.]+% chance to trigger:", re.I)


def _lift_bare_chance(effs: list[Effect]) -> list[Effect]:
    out: list[Effect] = []
    for eff in effs:
        if eff.sub_effects:
            eff.sub_effects = _lift_bare_chance(eff.sub_effects)
        if eff.kind != TRIGGER or not eff.condition or eff.condition == "on_attack":
            out.append(eff)
            continue
        keep, lifted = [], []
        for sub in eff.sub_effects:
            if (sub.kind == TRIGGER and sub.condition == "on_attack"
                    and _BARE_CHANCE_TRIG.match((sub.raw or "").strip())):
                sub.condition = eff.condition        # 바깥 이벤트를 물려받는다
                lifted.append(sub)
            else:
                keep.append(sub)
        if not lifted:
            out.append(eff)
            continue
        eff.sub_effects = keep
        if keep:                                     # 본문이 통째로 확률절이었으면 빈 껍데기는 버린다
            out.append(eff)
        out.extend(lifted)
    return out
