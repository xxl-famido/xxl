"""English stack/status names -> Korean, for display.

The parser captures stack names from the English skill text (desc_en); this map
(extracted from the aligned Korean text, then curated) renders them in Korean
for logs. Unmapped names fall through unchanged.
"""
from __future__ import annotations

STACK_KR: dict[str, str] = {
    "Arcane Focus": "마도 집중",
    "Battle Spirit": "전의",
    "Blackey": "흑구",
    "Whitey": "백구",
    "Afterglow": "추말",
    "Divine Rune": "서인",
    "Blazing Stride": "열화질보",
    "Bloodthirst Mark": "호혈표지",
    "Chisel Marks": "각흔",
    "Command Callout": "전술 호령",
    "Discount Coupon": "할인 쿠폰",
    "Divine Rune": "서인",
    "Dragon's Ire": "용의 분노",
    "Dragonforce": "용족의 위압",
    "Energy Charge": "체력응축",
    "Five-Peak Myriad": "오봉만상",
    "Wavetime": "파도 체이싱",
    "Neon Mark": "네온 표식",
    "Opening": "빈틈",
    "Spotlight": "스포트라이트",
    "Encirclement": "합위",
    "Loosened Up": "근육 활동",
    "Paralysis Immunity": "마비 면역",
    "Poisoned": "중독",
    # 최유현: 영어는 3스택을 한 이름으로 합쳐 표기(엔진도 단일 스택으로 모델). 한국어 원문은 3개 분리.
    "Stir-Fry, Slow Cook, and Secret Spices": "센 불에 볶기·약한 불에 끓이기·비법 향신료",
    "Gale Breath": "란의 기운",
    "Gunpowder": "화약",
    "Hellhound": "지옥의 사냥개",
    "Hyperfocus": "집중",
    "Holy Wrath": "성노",
    "Kuzushi": "파세",
    "Jigotai": "반격 자세",
    "Fearless": "불굴",
    "Hunter's Moon": "사냥의 달",   # 적월의 코드B 파2
    "Reaper": "수확자",
    "Sharpness": "봉망",
    "Hooked": "입질",
    "Judgment": "심판",
    "Lunar Pounce": "월지호비",
    "Pursuit": "추격",
    "Qi Surge: Tiger": "내기혼신·호",
    "Reduced Damage Output": "주는 데미지 감소",
    "Secret Spices": "비법 향신료",
    "Slow Cook": "약한 불에 끓이기",
    "Solar Flight": "일지어천",
    "Splashing Blessing": "물보라의 축복",
    "Stir-Fry": "센 불에 볶기",
    "Strategic Insight": "전술 판독",
    "Taunt": "조롱",
    "Sleep": "수면",
    "Tidefang": "해일의 송곳니",
    "Water Bullet": "상어 수탄",
    "Vulnerable": "열상",
    "Aura": "위용",            # 하쿠이 필살 【위용】(4턴) — 파2 게이트
    "Supplication": "기원",    # 하쿠이 파3 【기원】(아군 필살마다 +1, 중첩별 2턴, 최대 4)
    "Code: X": "코드X",        # 코드XY 파2·파3 전환 상태(필살기 시 코드X — 주는 데미지 +15%)
    "Code: Y": "코드Y",        # 코드XY 1턴째·보통 공격 시 코드Y — 받는 데미지 −15%
    "Weaken": "취약",          # 코드XY 필살기 시 목표물 【취약】(3턴) — 파2·파5 게이트(능력치 효과 없음)
    "Focus": "비축",           # 코드XY 도장 패시브 【비축】(보통 공격마다 +1, 중첩별 5턴, 최대 3)
    "Fireline": "방화선",       # 델라크로이 파2 【방화선】(보통 공격마다 +1, 최대 10 — 필살기 시 중첩 수만큼 받는 배리어·치료 +3%)
    "Aegis": "용의 숨결 가호",  # 델라크로이 파3 【용의 숨결 가호】(필살기 시 4턴) — 방화선 5중첩·매 턴 배리어 게이트
    "Framing": "피사체 선정",   # 말폰 파2·파3 【피사체 선정】(보통 공격·3턴마다 +1, 중첩별 4턴, 최대 3)
    "Letter": "우편",          # 와그 파2·파3 【우편】(아군 피격·방어 시 +, 최대 12 — 필살기 시 중첩 수만큼 소포)
    "Naughty List": "나쁜 아이 명단",   # 클라우스 파2(적에게, 최대 15 — 필살기 시 적 전체 중첩 합만큼 적 받는 데미지 +2%)
    "Good Kid Stamp": "착한 아이 도장",  # 클라우스 파2(다른 아군에게 — 필살기 시 팀 중첩 합만큼 아군 주는 데미지 +2%)
    "Gift Roulette": "선물 룰렛",        # 클라우스 파3(최대 4 — 필살기 시 중첩 수마다 다른 아군 버프)
    "Package": "소포",         # 와그 파2 【소포】(최대 12 — 다른 아군 공격 시 중첩 수만큼 발동 피해 후 제거)
}

# 영문 스택명이 다른 동료와 겹칠 때 그 동료 스킬의 표시 이름(소유자 char id → 영문 → 한국어). 스택은 유닛마다 따로라
# 동작은 겹치지 않고 표시만 갈린다 — 효과의 owner 로 먼저 찾고, 없으면 STACK_KR.
STACK_KR_BY_OWNER: dict[int, dict[str, str]] = {
    10447: {"Focus": "초점 맞추기"},   # 말폰 【초점 맞추기】(en 'Focus' = 코드XY 【비축】과 같은 영문)
}


def kr(name: str | None, owner: int = 0) -> str:
    """Return the Korean stack name, or the original if unmapped/empty.
    owner(효과 소유 char id)가 주어지면 그 동료의 이름표(STACK_KR_BY_OWNER)를 먼저 본다."""
    if not name:
        return name or ""
    if owner:
        own = STACK_KR_BY_OWNER.get(owner)
        if own and name in own:
            return own[name]
    return STACK_KR.get(name, name)


# buff stat channel -> short Korean label (for buff-based "stacks" e.g. 쿼터백)
STAT_KR_LABEL: dict[str, str] = {
    "base_atk_pct": "기초ATK",
    "atk_pct": "ATK",
    "atk_flat": "고정ATK",
    "max_hp_pct": "최대HP",
    "base_max_hp_pct": "기초최대HP",
    "dmg_dealt_pct": "주는딜",
    "basic_eff_pct": "평타뎀",
    "ex_eff_pct": "EX효과",
    "trigger_eff_pct": "발동효과",
    "dmg_taken_pct": "받는딜",
    "dot_taken_pct": "받는 지속딜",
    "dot_dealt_pct": "지속딜 증가",
    "type_adv_dmg_pct": "상성 추가뎀",
    "heal_recv_pct": "받는회복",
    "bar_recv_pct": "받는배리어",
    "dmg_taken_ex_pct": "필살기 받는딜",
    "dmg_taken_trig_pct": "발동 받는딜",
    "dmg_taken_big_pct": "큰 피격 받는딜",
    "dmg_taken_flat": "열상",
    "lifesteal_pct": "흡혈",
}


def stat_kr(stat: str | None) -> str:
    return STAT_KR_LABEL.get(stat or "", stat or "?")
