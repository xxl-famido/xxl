"""Run and pretty-print team-vs-dummy simulations for comparison.

A team is an ordered list of CharSpec (order = battle position, 1-based).
``run_team`` resolves kits, simulates, and returns per-character damage plus
totals; ``format_result`` renders a turn log and summary.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .effects import CD_MOD, DAMAGE, TRIGGER
from .engine import BattleState, simulate
from .altar import MAX_CD_PLUS
from .kit import ResolvedKit, resolve_kit
from .stats import MAX_LEVEL, Investment

# 기본 행동 우선순위: ①역할군 ②포지션.  역할군 순서(ERoleKind class):
#   버퍼(4)=1 → 방해(5)=2 → 힐러(3)=3 → 탱커(2)=4 → 딜러(1)=5
ROLE_RANK = {4: 1, 5: 2, 3: 3, 2: 4, 1: 5}
# 특이 캐릭터 역할순위 오버라이드 (사용자 지정)
SPECIAL_ROLE_RANK = {
    10421: 4.5,   # 파미도 = 딜러(5)와 탱커(4) 사이
    10401: 5.5,   # 아누비로스 = 방해지만 하이퍼캐리 → 딜러보다 늦게(팀 셋업 다 받고)
    10436: 5.6,   # 모이루 = 방해지만 '아군 평타 → 추격 중첩 → 방어로 필살CD 감소' 콤보라
                  #          평타 아군 뒤에 행동해야 방어 시 추격이 쌓여있음 (딜러·아누비로스보다 늦게)
    10439: 5.7,   # 욱영 = 도장 '자신+인접 행동회복'이 '이미 행동한' 아군만 유효하므로 인접 아군
                  #          둘 다보다 나중에 행동해야 양쪽 다 회복(배터리). 딜러·모이루보다 늦게.
    10410: 6.0,   # 임부언 = 궁이 P1 캐리에게 CD-3+추가행동 → 캐리가 한 번 궁을 쏜 '뒤' 행동해야
                  #          post-궁 CD(3)를 0으로 리셋해 추가행동이 두 번째 궁이 됨. 모두보다 마지막.
}


def default_priority(char_id: int, kind: int, position: int) -> float:
    """역할군 순위 + 포지션(소수점 tiebreak)로 행동 우선순위 계산."""
    rank = SPECIAL_ROLE_RANK.get(char_id, ROLE_RANK.get(kind, 9))
    return rank + position * 0.01


def default_rotation(cd: int) -> str:
    """필살기 cd 기반 표준 로테이션 (게이지 0 시작).

    게이지는 매턴 +1, cd만큼 차면 궁 사용. 첫 궁은 cd턴 충전 뒤(T{cd+1}),
    이후 cd턴마다 반복. 즉 선행은 평×cd + 궁, 반복은 평×(cd-1) + 궁.
    cd3 -> 평평평궁|평평궁, cd2 -> 평평궁|평궁, cd1 -> 평궁|궁.
    """
    cd = max(cd, 1)
    return "평" * cd + "궁" + "|" + "평" * (cd - 1) + "궁"


def _turn1_cd_delta(kit: ResolvedKit) -> int:
    """필살 cd를 줄이는 1턴차 패시브(on_turn 1 -> CD_MOD)의 합. 음수면 단축."""
    total = 0
    for psv in kit.passives:
        for eff in psv.effects:
            if eff.kind == TRIGGER and eff.condition == "on_turn" and eff.trigger_param == 1:
                for s in eff.sub_effects:
                    if s.kind == CD_MOD:
                        total += int(s.magnitude)
    return total


def first_fatal_turn(kit: ResolvedKit) -> int:
    """기본 계획의 첫 필살 턴 = 엔진 런타임 CD 가 처음 0 이 되는 턴.

    게이지는 fatal_cd 로 시작 → 1턴 시작(행동 전) on_turn CD 변동 Δ(음수 = 단축) → 매 턴 끝 −1. 그래서 첫 필살은
    max(1, cd+Δ+1)턴이다 — 전량 감소(cd+Δ≤0, 멍 Lv10)는 1턴, 부분 감소(하쿠이 5−4=1, 제단 402 의 멍 4−3=1)는
    cd+Δ+1턴, 감소 없음은 cd+1턴. auto_rotation 과 sim_api.char_meta(firstFatal → v2 플래너)가 같은 값을 본다.
    (해석 10444-P4-turn1-cd · 엔진 CD 모델)"""
    return max(1, kit.fatal.cd + _turn1_cd_delta(kit) + 1)


def _fatal_deals_damage(kit: ResolvedKit) -> bool:
    """필살기 자체가 데미지를 내는가 (하위 효과 포함)."""
    def walk(effs) -> bool:
        for e in effs:
            if e.kind == DAMAGE or walk(e.sub_effects or []):
                return True
        return False
    return walk(kit.fatal.effects)


def auto_rotation(kit: ResolvedKit) -> str:
    """kit 기반 표준 로테이션. 1턴차 CD 감소 패시브(예: 멍)를 반영해 첫 궁을
    T1로 당김. 멍(cd3, -3) -> 궁평평궁|평평궁, 리카노(cd3) -> 평평평궁|평평궁."""
    from .engine import _self_extra_actions
    if kit.fatal.cd >= 30:                    # 제토(전투당 1회 필살): 전부 평타로 램프,
        return "평|평"                         # 엔진이 마지막 턴에 미사용 필살을 자동 발동
    if _self_extra_actions(kit) > 0:          # 이태호(매턴 2회, 테세 전환): 첫 행동만 궁, 나머지 평타
        return "궁|평"
    cd = max(kit.fatal.cd, 1)
    loop = "평" * (cd - 1) + "궁"
    # cd1이면 반복 구간이 '궁' 하나뿐이라 평타를 한 번도 하지 않는다. 필살기 자체에
    # 데미지가 없는 캐릭터는 딜이 전부 '평타 시 발동' 조건이라 이 로테로는 0딜이 된다
    # (이태호 도장 미해제). 그런 경우 필살은 발동 조건을 채우는 용도이므로 **최소 1회만**
    # 쓰고 나머지는 평타로 간다. 로스터 전수 확인 결과 해당하는 건 이 한 경우뿐이다.
    if "평" not in loop and not _fatal_deals_damage(kit):
        return "궁|평"
    lead = cd + _turn1_cd_delta(kit)          # 첫 필살 전 보통 공격 수 (= first_fatal_turn − 1)
    if lead <= 0:                             # 필살이 1턴에 준비됨
        return "궁" + loop + "|" + loop
    # 부분 감소(하쿠이 cd5·1턴 −4 → '평궁|평평평평궁')도 런타임 준비 턴에 첫 필살. 감소 없으면 종전과 같은 '평'×cd
    return "평" * lead + "궁" + "|" + loop


def is_cycle_rotation(rotation: str) -> bool:
    """auto_rotation 의 표준 주기('평…궁|평…궁' — 반복 구간이 필살로 끝남)인가. 특수 리듬은 아니다:
    제토 '평|평'(마지막 턴 1회) · 이태호/피해 없는 CD1 '궁|평'(첫 행동만). 이 경우에만 자동 계획 당김을 건다."""
    return bool(rotation) and rotation.split("|")[-1].endswith("궁")


@dataclass
class CharSpec:
    char_id: int
    level: int = MAX_LEVEL  # 최대 레벨
    evo: int = 5          # 별 (5성 풀돌)
    pevo: int = 0         # 성급 안의 진화 단계 (상한 (evo+1)*5-1, ★5는 0)
    compat: int = 5       # 육성도 만렙 (+20%)
    skill_level: int = 10
    # 슬롯별 스킬 레벨 {'basicAtk'|'ultimate'|'sigil'|'passive0'..: 1~10}.
    # None이면 skill_level 을 전 슬롯에 적용(기존 동작).
    skill_levels: dict | None = None
    rune: bool = True     # 도장 해제 (ultimate -> sigil 룬필살기). ★3 미만이면 엔진이 강제로 끔
    rotation: str | None = None  # 행동 지정 '평평방궁|평방궁' (None=기본정책)
    fed_action: "str | dict | None" = None  # 이태호 전용: 임부언 fed 추가행동 — dict={turn:토큰}(턴별) 또는 str(단일). None=기본 평타
    ally_ult_after: bool = False   # 욱영 전용: ON이면 인접 아군이 욱영 궁 후 회복행동에서 궁 (배터리 최적화)
    position: int | None = None  # 전열 위치 1~5 (None=리스트 순서). 더미는 최소 position 타격
    priority: int | None = None  # 행동 순서 (None=position). 낮을수록 먼저 행동
    atk_bonus: int = 0           # 도장 강화: 기본 ATK 가산
    hp_bonus: int = 0            # 도장 강화: 기본 HP 가산
    ult_mode: str = "fixed"      # 궁극기 사용 방식: fixed(계획 턴·차면 즉시) / strict(계획 턴만) / asap(준비되면 바로)
    ult_keep_def: bool = True    # asap·궁 맞추기 에서 계획의 방어 턴은 방어 유지
    ult_assist: bool = False     # 확률 쿨 감소를 계획에 맞춰 성공으로 보기 — 직접 계획·타임라인·연동이 있을 때만 적용

    def investment(self) -> Investment:
        return Investment(level=self.level, evo=self.evo, pevo=self.pevo,
                          compat=self.compat)

    def levels(self) -> "int | dict":
        """resolve_kit 에 넘길 스킬 레벨 (슬롯별 dict 또는 단일 정수)."""
        return self.skill_levels if self.skill_levels else self.skill_level


@dataclass
class TeamResult:
    state: BattleState
    names: list[str]
    per_char_damage: dict[str, float] = field(default_factory=dict)
    total_damage: float = 0.0
    turns: int = 0

    @property
    def dps(self) -> float:
        return self.total_damage / self.turns if self.turns else 0.0


def run_team(specs: list[CharSpec], n_dummies: int = 1, max_turn: int = 10,
             seed: int = 0, enemy_hits: int = 0, turn_orders: dict | None = None,
             force_proc: bool = False, enemy_aoe: bool = False,
             dummy_element: int = 0, hp10: bool = False,
             incoming_hp_pct: int = 0, turn_plans: dict | None = None,
             never_proc: bool = False,
             altar: list[int] | None = None,
             sync_groups: list[dict] | None = None,
             altar_procs: bool = True,
             turn_damage: list[float] | None = None,
             turn_damage_hits: int = 0,
             allow_death: bool = True) -> TeamResult:
    """Resolve the team (list order = position 1..N) and simulate.

    turn_damage: 턴 피해 모드 — 턴별 아군 전체 최대HP n%(index=turn-1). None=끔.

    altar: 걸려 있는 길드 제단 Id 목록(altar.resolve_altars). None/[] = 미사용(결과 불변).
    sync_groups: 궁 맞추기(연동) 그룹 — **포지션(1-based)** 기준 [{"anchor": p, "members": [(p, order[, base, bonus])], "miss": …}].
                 base: 앵커 궁 턴의 멤버 기본 행동(fatal=같이 궁 / defend / basic), bonus: 앵커가 준 추가 행동에서 궁.
                 여기서 슬롯(0-based)으로 바꿔 simulate 에 넘긴다.
    altar_procs: False = 제단 확률 트리거 미설치(플래너 프로브).
    """
    specs = specs[:5]
    kits = [resolve_kit(s.char_id, s.investment(), s.levels(), s.rune) for s in specs]
    for kit, s in zip(kits, specs):          # 도장 강화: 기본 ATK/HP 가산
        kit.atk += int(s.atk_bonus)
        kit.hp += int(s.hp_bonus)
    # 길드 제단 402 "필살기 최대 CD +1": CD 길이 자체가 늘어나므로 킷 수준에서 더한다 — 자동 로테이션
    # (auto_rotation)과 초기 충전(게이지 0 → fatal_cd 턴 대기)이 같은 값을 보게. 시뮬 내부 버프가 아님.
    cd_plus = sum(MAX_CD_PLUS.get(a, 0) for a in (altar or []))
    if cd_plus:
        for kit in kits:
            kit.fatal.cd += cd_plus
    # 위치(slot): 지정 시 position-1, 아니면 리스트 순서
    slots = [(s.position - 1) if s.position else i for i, s in enumerate(specs)]
    # 우선순위: 지정 시 그 값, 아니면 역할군+포지션 기본값
    priorities = [
        s.priority if s.priority is not None
        else default_priority(s.char_id, kit.kind, slot + 1)
        for s, kit, slot in zip(specs, kits, slots)
    ]
    # rotation: 지정 시 그대로, 아니면 kit 기반 자동(1턴차 CD감소 패시브 반영)
    rotations = [s.rotation if s.rotation is not None else auto_rotation(kit)
                 for s, kit in zip(specs, kits)]
    # 자동 계획(사용자 계획 없음 + 표준 주기)인 동료는 외부 확정 CD 감소(하쿠이)로 찬 필살을 당겨 쓴다(해석 10444-AUTO-pull)
    auto_rots = [s.rotation is None and is_cycle_rotation(r) for s, r in zip(specs, rotations)]
    fed_actions = [s.fed_action for s in specs]   # 이태호 임부언 fed 추가행동 토큰(None=기본 평타)
    pos2slot = {s.position if s.position else i + 1: slot for i, (s, slot) in enumerate(zip(specs, slots))}
    # 확률 쿨 감소 가정은 '궁을 쓸 턴을 정해 둔' 캐릭터에만 — 직접 계획(rotation 지정)·명시 타임라인·연동 멤버/앵커.
    # 자동(계획 없음) 캐릭터에 켜 두면 확률 감소를 잃고 기본 주기만 남으므로 적용하지 않는다(확률 그대로).
    synced = {int(g.get("anchor", -1)) for g in (sync_groups or [])}
    synced |= {int(m[0]) for g in (sync_groups or []) for m in g.get("members", [])}
    ult_policies = [{"mode": s.ult_mode, "keepDef": s.ult_keep_def,
                     "assist": s.ult_assist and (s.rotation is not None or bool(turn_plans)
                                                 or (s.position or i + 1) in synced)}
                    for i, s in enumerate(specs)]
    # 멤버 항목은 (포지션, order) 또는 (포지션, order, base, bonus) — 첫 원소만 슬롯으로 바꾸고 나머지는 그대로
    groups_slot = [{"anchor": pos2slot.get(g.get("anchor"), -1),
                    "members": [(pos2slot.get(m[0], -1), *m[1:]) for m in g.get("members", [])],
                    "miss": g.get("miss", "wait")}
                   for g in (sync_groups or [])]
    ally_ult_afters = [s.ally_ult_after for s in specs]   # 욱영 토글
    state = simulate(kits, n_dummies=n_dummies, max_turn=max_turn, seed=seed,
                     rotations=rotations, slots=slots, priorities=priorities,
                     enemy_hits=enemy_hits, turn_orders=turn_orders, force_proc=force_proc,
                     enemy_aoe=enemy_aoe, dummy_element=dummy_element, hp10=hp10,
                     fed_actions=fed_actions, incoming_hp_pct=incoming_hp_pct,
                     ally_ult_afters=ally_ult_afters, turn_plans=turn_plans,
                     never_proc=never_proc, altar=altar,
                     ult_policies=ult_policies, sync_groups=groups_slot, altar_procs=altar_procs,
                     turn_damage=turn_damage, turn_damage_hits=turn_damage_hits,
                     allow_death=allow_death, auto_rots=auto_rots)
    names = [u.name for u in state.allies]
    per_char = {u.name: u.damage_dealt for u in state.allies}
    total = sum(per_char.values())
    return TeamResult(state=state, names=names, per_char_damage=per_char,
                      total_damage=total, turns=max_turn)


def format_result(result: TeamResult, specs: list[CharSpec]) -> str:
    lines: list[str] = []
    lines.append("=" * 64)
    lines.append("팀 구성 (포지션 순):")
    for i, (u, s) in enumerate(zip(result.state.allies, specs), 1):
        rune = " 도장ON" if s.rune else ""
        lines.append(f"  P{i} {u.name}: ATK {u.base_atk} HP {u.max_hp} "
                     f"(Lv{s.level} 별{s.evo} 육성도{s.compat} 스킬{s.skill_level}{rune})")
    lines.append("=" * 64)
    lines.append(f"전투 로그 ({result.turns}턴, 타겟더미):")
    cur = 0
    for ev in result.state.log:
        if ev.turn != cur:
            cur = ev.turn
            lines.append(f"-- T{cur} --")
        amt = f"  [{ev.amount:,.0f}]" if ev.amount else ""
        lines.append(f"   {ev.actor}: {ev.text}{amt}")
    lines.append("=" * 64)
    lines.append("캐릭터별 데미지:")
    for name, dmg in sorted(result.per_char_damage.items(),
                            key=lambda kv: -kv[1]):
        share = dmg / result.total_damage * 100 if result.total_damage else 0
        lines.append(f"  {name}: {dmg:,.0f} ({share:.1f}%)")
    lines.append(f"총 데미지: {result.total_damage:,.0f}  |  "
                 f"DPS/turn: {result.dps:,.0f}")
    if result.state.unapplied:
        lines.append("-" * 64)
        lines.append("미적용/미모델링 (이 전투에서 적용 안 된 효과):")
        from collections import Counter
        cats: Counter = Counter()
        for k, v in result.state.unapplied.items():
            cats[k.split(":")[0] if k.startswith("미파싱") else k] += v
        for k, v in cats.most_common():
            lines.append(f"  {v:>4}  {k}")
    return "\n".join(lines)
