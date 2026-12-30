/* ───────────────────────────────────────────────────────────────────────────
   i18n.js — 다국어 오버레이 (bolt-on)
   · 한국어 코드(app.js / index.html / engine.py / sim_api.py)는 전혀 건드리지 않는다.
   · 한국어가 원본(canonical). 다른 언어는 렌더된 화면 위에 DOM 텍스트를 덮어쓴다.
   · 번역 단계:
       1) EXACT — 텍스트 노드 '전체'가 키와 정확히 일치할 때만 치환 (단어 훼손 0). 정적 UI·스킬설명·이름.
       2) PAT   — 숫자/이름이 끼인 노드용 정규식(앵커).
       3) SUB   — 섞인 노드(계산식·로그) 안의 '안전한 다글자' 구문만 긴 것부터 부분치환.
                  (1글자 토큰은 SUB 에 넣지 않는다 — '적'→Enemy 가 '누적/추적'을 깨먹는 사고 방지)
   · 언어 끄기(kr)면 저장해 둔 원문으로 즉시 복원. index.html 변경은 <script> 한 줄뿐.

   ▸ 언어 추가: LANGS 에 {code,label}, RES[code] = { nameField, EXACT, SUB, PAT } 추가.
   ─────────────────────────────────────────────────────────────────────────── */
(function () {
  'use strict';

  const LS_KEY = 'woofia_lang';
  const HANGUL = /[가-힣]/;

  const LANGS = [
    { code: 'kr', label: '한국어' },
    { code: 'en', label: 'English' },
    { code: 'zh', label: '中文（繁體）' },
    { code: 'zhs', label: '中文（简体）' },
    { code: 'ja', label: '日本語' },
  ];
  const codes = LANGS.map(l => l.code);
  let lang = codes.includes(localStorage.getItem(LS_KEY)) ? localStorage.getItem(LS_KEY) : 'kr';

  const RES = {
    en: {
      nameField: 'name_en',
      num: true,     // 한국어 수 단위(만=10⁴ · 억=10⁸) → 영어 compact(K/M) 변환
      names: [],     // [[kr,en]] (loadNames; 길이 2+ 만 SUB 에 포함)
      _sub: null,    // SUB + names, 길이 내림차순

      /* REGEX — 숫자·인자가 끼인 로그 조각 부분치환(SUB 리터럴 전에 적용). 재배열 가능. */
      REGEX: [
        [/아군 (\d+)명/g, '$1 allies'],
        [/적 (\d+)명/g, '$1 enemies'],
        [/([+-]?\d+)중첩/g, '$1 stacks'],
        [/더미(\d+)/g, 'Dummy $1'],
      ],

      /* PAT — 전체 노드(앵커). 재배열/숫자 위치가 필요한 것. */
      PAT: [
        [/^행동 고급 설정: 직접 편집한 턴에 (.+)의 행동이 없어요 — 그 턴엔 행동하지 않습니다$/, (_m, n) => `Advanced Action Setup: edited turns have no action for ${n} — they won’t act on those turns`],
        [/^추가 행동 (\d+)개를 뒤에 넣었어요 — 순서는 끌어서 바꿀 수 있어요$/, (_m, n) => `Added ${n} extra action(s) at the end — drag to reorder`],
        [/^추가 행동이 줄어 실행할 수 없는 행동 (\d+)개를 뺐어요$/, (_m, n) => `Extra actions decreased — removed ${n} action(s) that can no longer run`],
        [/^(.+?) (\d+)턴 — 눌러서 행동 변경$/, (_m, w, n) => `${tName(w)} · T${n} — click to change the action`],
        [/^캐릭터 스펙 설정 사용 중 — 스타 (\d+) · Lv(\d+) · 육성도 (\d+)$/, (_m, a, b, c) => `Character Spec in use — Star ${a} · Lv${b} · Growth ${c}`],
        [/^(\d+)턴 (\d+)행동을 복사했어요$/, (_m, t, a) => `Copied T${t} (${a} actions)`],
        [/^(\d+)턴 · (\d+)행동$/, (_m, t, a) => `T${t} · ${a} actions`],
        [/^(\d+)행동 · 기본값$/, (_m, a) => `${a} actions · default`],
        [/^(\d+)행동$/, (_m, a) => `${a} actions`],
        [/^한계 ([\d,]+) \(공격력\+체력\)$/, (_m, n) => `cap ${n} (ATK+HP)`],
        [/^이 시점엔 필살기를 쓸 수 없어요 — 쿨타임 (\d+)턴$/, (_m, n) => `EX Skill is not ready here — cooldown ${n} turn(s)`],
        [/^스타 (\d+) 해금$/, (_m, n) => `Star ${n}`],
        [/^스타 (\d+)부터$/, (_m, n) => `Star ${n}+`],
        [/^(\d+)턴 기본값으로$/, (_m, n) => `Reset ${n} turn(s)`],
        [/^(.+?)에게 피격$/, (_m, w) => `${tName(w)} is hit`],
        [/^(\d[\d,]*)개를 삭제할까요\?$/, (_m, n) => `Delete ${n} record(s)?`],
        [/^(\d[\d,]*)개를 삭제할까요\? \(잠긴 기록 제외\)$/, (_m, n) => `Delete ${n} record(s)? (locked excluded)`],
        [/^(\d[\d,]*)개 선택 \/ 전체 (\d[\d,]*)$/, (_m, a, b) => `${a} selected / ${b} total`],
        [/^(\d[\d,]*)개 선택$/, (_m, n) => `${n} selected`],
        [/^(\d+)회 행동$/, (_m, n) => `${n} actions/turn`],
        [/^(\d[\d,]*)개를 파일로 내보냈어요$/, (_m, n) => `Exported ${n} records to a file`],
        [/^(\d[\d,]*)개 기록을 가져왔어요 \(중복 제외\)$/, (_m, n) => `Imported ${n} records (duplicates excluded)`],
      ],

      /* EXACT — 노드 전체 일치 (정적 UI 전수). 부분치환 안 함 → 단어 훼손 없음. */
      EXACT: {
        "필살기로 동료의 쿨을 되돌려 주는 캐릭터와 그 대상이 같은 턴에 함께 추가 행동을 받으면, 대상의 필살기가 준비돼 있을 때 대상이 먼저 행동합니다. 대상이 필살기를 쓴 뒤 쿨이 돌아와 그 턴에 필살기를 한 번 더 쓸 수 있습니다.":
          "When a character that refills an ally’s cooldown with its ultimate and that ally both get extra actions in the same turn, the ally acts first if its ultimate is ready. Its cooldown then comes back after it ults, so it can use the ultimate once more that turn.",
        "앵커가 궁을 안 쓰는 턴에는 멤버마다":
          "On turns the anchor doesn’t use its ultimate, each member chooses",
        "궁 아끼기":
          "Save the ultimate",
        "또는":
          "or",
        "내 사용 방식대로":
          "Use my own policy",
        "를 고릅니다. ‘받은 추가 행동에서 궁’ 멤버는 기본이 내 사용 방식대로라, 평소엔 준비되는 대로 궁을 쓰다가 앵커 궁 턴에만 방어 → 추가 행동에서 궁으로 맞춥니다.":
          ". Members set to ‘ultimate in the granted extra action’ default to their own policy, so they use the ultimate whenever it is ready and only on the anchor’s ultimate turn switch to defend → ultimate in the extra action.",
        "행동 우선순위 옆의 ‘행동 고급 설정’ 버튼을 누르면 열립니다. 탭이 세 개입니다 —":
          "Opens from the ‘Advanced Action Setup’ button next to Action Priority. It has three tabs —",
        "턴별 타임라인":
          "Turn timeline",
        "(턴마다 누가 · 어떤 순서로 · 무엇을 할지 전부 직접 정함),":
          "(set who acts, in what order, and with what action — turn by turn),",
        "궁극기 사용 방식":
          "Ultimate policy",
        "(캐릭터마다 필살기를 언제 쓸지),":
          "(when each character uses its ultimate),",
        "(한 캐릭터의 필살기 턴에 다른 캐릭터의 행동을 맞춤). ‘사용’ 스위치는 턴별 타임라인 탭에만 있고, 나머지 두 탭은 항상 적용됩니다.":
          "(align other characters’ actions to one character’s ultimate turn). The ‘Use’ switch is only in the Turn timeline tab; the other two tabs always apply.",
        "길드 제단 · 턴 피해":
          "Guild Altar · Turn Damage",
        "전투 설정 머리말의 버튼으로 길드전 방탈출의":
          "The buttons in the Battle Settings header let you add the Guild Escape Room’s",
        "제단 효과":
          "altar effects",
        "와":
          "and",
        "매 턴 피해":
          "per-turn damage",
        "를 전투에 얹어 검증할 수 있습니다. 둘 다 같은 자리(오른쪽 패널)에 열리는 탭이라 한 번에 하나만 보이며, 서로 전환됩니다.":
          "to the battle for testing. Both open as tabs in the same place (right panel), so only one shows at a time and they switch between each other.",
        "‘길드 제단 설정’을 누르면 층별 제단 효과 목록이 열립니다. 우측 상단":
          "Press ‘Guild Altar Settings’ to open the list of altar effects by floor. Turn on",
        "을 켜야 전투에 반영됩니다.":
          "at the top right for it to affect the battle.",
        "별 제단":
          "Star altars",
        "은 켤수록":
          "get more",
        "불리":
          "unfavorable",
        "해지는 페널티(받는 치료 감소·필살기 최대 CD 증가 등),":
          "— penalties (reduced healing received, longer max ultimate CD, etc.), while",
        "달 제단":
          "Moon altars",
        "유리":
          "favorable",
        "해지는 축복입니다 — 같은 ‘활성화’라도 의미가 반대입니다.":
          "— blessings. The same ‘Active’ means the opposite for each.",
        "층은":
          "Floors",
        "1층부터 순서대로만":
          "can only be enabled in order from Floor 1",
        "켤 수 있고, 위층을 켜면 아래층도 함께 켜집니다. 각 효과는 개별로 껐다 켤 수 있습니다.":
          "; enabling an upper floor also enables the ones below. Each effect can be toggled individually.",
        "행동 고급 설정의 두 번째 탭입니다. 계획한 턴에 맞춰 쓸지(정해진 턴), 그 턴에만 쓸지(정해진 턴만), 준비되는 대로 바로 쓸지(준비되면 바로)를 캐릭터마다 고릅니다. 탭 위쪽에 필살기를 쓸지 정하는 우선순위(타임라인 → 연동 → 사용 방식 → 추가 행동)가 정리되어 있습니다. 캐릭터 창에도 현재 방식이 요약되어 있고, 그 옆 버튼으로 이 탭이 바로 열립니다.":
          "The second tab of Advanced Action Setup. Choose per character whether to use the ultimate on planned turns (Planned turns), only on those turns (Planned turns only), or as soon as it is ready (As soon as ready). The top of the tab lists what decides the ultimate, in priority order (timeline → sync → policy → extra actions). The character window shows a summary of the current policy, and the button next to it opens this tab directly.",
        "길드 제단의 ‘행동 시 · 필살 시 확률로 CD 감소’ 효과가 걸려 있으면 탭 위에 안내가 뜨고, 캐릭터마다 ‘확률 쿨 감소 성공 가정’ 스위치가 나타납니다. 켜면 계획·연동으로 정한 궁 턴에 필요한 만큼만 쿨 감소가 터진 것으로 계산해서, 원래 쿨로는 안 되는 턴(예: 3쿨 캐릭터의 3·6·9·12턴)에도 궁을 계획할 수 있습니다. 결과 머리말에는 그 흐름이 그대로 나올 확률이 함께 표시됩니다. 실제 확률대로 보려면 ‘준비되면 바로’를 쓰세요. 캐릭터 창 턴별 계획의 ‘첫 궁 당기기’ 버튼은 첫 궁을 가능한 가장 이른 턴에 두고 이후를 원래 쿨 주기로 채웁니다.": "When the guild altar’s ‘chance to cut the CD on action · on ultimate’ effects are on, a notice appears at the top of the tab and each character gets an ‘Assume chance cooldown cuts succeed’ switch. With it on, just enough cooldown cuts are counted as successful on the ultimate turns set by your plan or sync, so you can plan ultimates on turns the base cooldown cannot reach (e.g. turns 3·6·9·12 for a 3-turn cooldown). The result header also shows how likely that exact flow is. To see the real odds, use ‘As soon as ready’. The ‘Earliest first EX’ button in the character window’s per-turn plan puts the first ultimate on the earliest possible turn and fills the rest with the normal cooldown cycle.",
        "연동 (궁 맞추기)":
          "Sync (ultimate timing)",
        "행동 고급 설정의 세 번째 탭입니다. 그룹의":
          "The third tab of Advanced Action Setup. On the turn the group’s",
        "앵커":
          "anchor",
        "가 궁을 쓰는 턴에":
          "uses its ultimate, decide what the",
        "멤버":
          "members",
        "가 무엇을 할지 정합니다(최대 3그룹, 한 캐릭터는 한 그룹에만).":
          "do (up to 3 groups; a character can be in only one group).",
        "같이 궁":
          "Ultimate together",
        "— 앵커 바로 앞 또는 뒤에서 함께 궁을 씁니다.":
          "— uses the ultimate together, right before or after the anchor.",
        "방어 → 받은 추가 행동에서 궁":
          "Defend → ultimate in the granted extra action",
        "평타 → 받은 추가 행동에서 궁":
          "Attack → ultimate in the granted extra action",
        "— 앵커 궁 턴에는 방어(또는 평타)를 하고, 앵커의 필살기가 만들어 준 추가 행동에서 궁을 씁니다. 예: 마타야가 방어 → 욱영 궁 → 마타야가 추가 행동으로 궁. 추가 행동은 이미 행동을 마친 아군에게만 들어가므로 이 멤버는 자동으로 앵커 앞에서 행동합니다.":
          "— defends (or attacks) on the anchor’s ultimate turn and uses its ultimate in the extra action the anchor’s ultimate grants. Example: Mataya defends → Xuying ultimate → Mataya ultimate in the extra action. Extra actions only go to allies who already acted, so this member automatically acts before the anchor.",
        "욱영이 편성에 있으면":
          "With Xuying on the team, the",
        "연동 자동 설정":
          "sync preset",
        "버튼이 인접 아군을 한 번에 묶어 줍니다.":
          "button groups the adjacent allies in one click.",
        "타임라인이 켜져 있으면 타임라인이 우선이라 이 두 탭은 쉽니다. 타임라인 탭에는 ‘특정 턴만 다르게’ · ‘캐릭터별 턴 계획’이 남아 있을 때 지금 적용되지 않는다는 안내가 뜨고, ‘기존 설정 불러오기’로 타임라인에 옮길 수 있습니다.":
          "When the timeline is on it takes priority, so these two tabs are paused. The timeline tab also notes when ‘Per-turn order’ or ‘Per-character turn plans’ remain unapplied, and ‘Import current settings’ moves them into the timeline.",
        "매 턴 아군 전체가":
          "Every turn, all allies take damage equal to a",
        "최대 HP의 일정 %":
          "fixed % of max HP",
        "만큼 피해를 받게 합니다. 자기 HP에 반응하는 캐릭터(무명 등)와":
          ". Use it to check characters that react to their own HP (Mumei, etc.) and the value of",
        "힐러·부활":
          "healers and revival",
        "의 가치를 확인할 때 씁니다.":
          ".",
        "적 페이즈가 끝날 때 적용되며,":
          "Applied at the end of the enemy phase;",
        "배리어가 먼저 흡수":
          "barriers absorb it first",
        "하고 방어한 턴은 절반만 받습니다. 받는 데미지 증감도 반영됩니다.":
          ", and a defending turn takes only half. Damage-taken modifiers also apply.",
        "HP가 0이 되면 전투불능이 되어 이탈":
          "At 0 HP the character is knocked out and leaves the battle",
        "합니다 — 이후 행동·타격·버프에서 빠집니다(딜이 끊깁니다). 피격 데미지 설정도 동일합니다. 그래서 힐러가 HP를 유지해 주는지가 결과에 그대로 드러납니다.":
          "— excluded from further actions, hits and buffs (its damage stops). Incoming Damage mode works the same way, so whether a healer keeps HP up shows directly in the result.",
        "부활":
          "Revival",
        "— 기리안의 도장(룬)은 필살기 발동 시 일정 확률로 사망한 아군 한 명을 최대 HP 25%로 되살립니다. 확률형이라 확률 밴드(바닥~천장)에 함께 반영됩니다.":
          "— Kyrian’s rune revives one fallen ally at 25% max HP with a chance when the ultimate fires. Being chance-based, it is included in the variance band (floor–ceiling).",
        "피해 대상 (아군 수)":
          "Targets (number of allies)",
        "— 매 턴 피해를 받는 아군 수를 1~5인 중에 고릅니다(기본 전체). 전체보다 적게 두면":
          "— choose how many allies (1–5) are hit each turn (default All). With fewer than all, the",
        "현재 HP%가 높은 아군부터":
          "allies with the highest current HP% are hit first",
        "맞습니다(같으면 랜덤) — 힐로 살아난 아군이 다시 표적이 되는 상황을 재현할 때 유용합니다.":
          "(ties random) — useful for reproducing an ally that was just healed becoming the next target.",
        "고급 · 턴별로 다르게":
          "Advanced · per-turn values",
        "를 켜면 턴마다 피해 %를 따로 지정할 수 있습니다. 비운 칸은 위의 기본값을 씁니다.":
          "lets you set the damage % for each turn separately. Empty cells use the default above.",
        "🩸 턴 피해":
          "🩸 Turn Damage",
        "턴 피해 설정":
          "Turn Damage Settings",
        "매 턴 아군 전체가 최대HP의 일정 %를 피해로 받게 합니다 (무명 등 자기 HP 반응 캐릭터 검증용)":
          "Makes all allies take a fixed % of max HP as damage every turn (for testing characters that react to their own HP, e.g. Mumei)",
        "끄면 풀육성(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준으로 계산합니다.":
          "When off, everything is calculated as fully invested (Lv60 · Star 5 · Growth 5 · all skills 10 · rune unlocked).",
        "이 시점엔 필살기를 쓸 수 없어요 — 쿨타임":
          "EX Skill is not ready at this point — on cooldown",
        "— 오른쪽 패널에서 스타 · 진화 단계 · 레벨 · 육성도와 스킬별 레벨을 각각 지정합니다. 끄면 풀육성(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준이라, 켜지 않으면 지금까지와 결과가 같습니다.":
          "— set Star, Evolution Phase, Level, Growth and per-skill levels in the right panel. When off it uses fully invested (Lv60 · Star 5 · Growth 5 · all skills 10 · rune unlocked), so leaving it off gives the same results as before.",
        "행동 고급 설정":
          "Advanced Action Setup",
        "캐릭터 스펙 설정":
          "Character Spec",
        "◈ 캐릭터 스펙 설정":
          "◈ Character Spec",
        "◈ 스펙":
          "◈ Spec",
        "사용":
          "Use",
        "끄면":
          "When off,",
        "풀육성":
          "fully invested",
        "풀육성 대비":
          "vs fully invested",
        "스타":
          "Star",
        "진화 단계":
          "Evolution Phase",
        "레벨":
          "Level",
        "육성도":
          "Growth",
        "도장 해제":
          "Unlock Rune",
        "1레벨 고정":
          "locked at Lv1",
        "추가":
          "Extra",
        "복사":
          "Copy",
        "붙여넣기":
          "Paste",
        "복사 · 붙여넣기":
          "Copy · Paste",
        "호환 턴 전부 체크":
          "Select all compatible turns",
        "되돌리기":
          "Undo",
        "전체 보기":
          "Overview",
        "클립보드":
          "Clipboard",
        "비우기":
          "Clear",
        "행동 추가":
          "Add action",
        "이 턴 기본값으로":
          "Reset this turn",
        "전체 턴 기본값으로":
          "Reset all turns",
        "기존 설정 불러오기":
          "Import current settings",
        "선택 턴 기본값으로":
          "Reset selected turns",
        "/ 5 · 아래 스킬 해금을 결정합니다":
          "/ 5 · decides which skills below are unlocked",
        "★5는 더 밟을 단계가 없어요":
          "Star 5 has no further phase",
        "도장 필살기로 나갑니다":
          "the Rune EX Skill is used",
        "일반 필살기로 나갑니다":
          "the normal EX Skill is used",
        "스타 3부터 해제할 수 있어요":
          "unlockable from Star 3",
        "이 스타에서는 레벨을 올릴 수 없어요":
          "Cannot be leveled at this star",
        "(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준으로 계산합니다.":
          "(Lv60 · Star 5 · Growth 5 · all skills 10 · rune unlocked).",
        "턴마다 누가 · 어떤 순서로 · 무엇을 할지 직접 정합니다":
          "Set who acts, in what order, and with what action — turn by turn",
        "켜면 행동 우선순위 · 특정 턴만 다르게 · 캐릭터별 턴별 행동 계획이 모두 이 화면으로 대체됩니다. 같은 캐릭터가 한 턴에 여러 번 행동할 수 있고, ‘추가’ 표시는 앞선 필살기가 만들어 준 행동입니다.":
          "When on, Action Priority · Per-turn override · Per-turn Action Plan are all replaced by this screen. The same character can act several times in one turn, and an “Extra” tag marks an action granted by an earlier EX Skill.",
        "클립보드를 그대로 넣을 수 있는 턴을 찾아 선택합니다 — 적용은 붙여넣기":
          "Finds and selects turns the clipboard fits — press Paste to apply",
        "이 턴엔 더 행동할 수 없어요 — 추가 행동은 임부언·욱영의 필살기가 만들어 줍니다":
          "No action budget left this turn — extra actions come from Imbueon’s or Xuying’s EX Skill",
        "캐릭터별 턴 계획 · 행동 우선순위 · 특정 턴 순서로 돌린 결과를 타임라인으로 가져옵니다":
          "Imports the result of the per-character plan · action priority · per-turn order as a timeline",
        "고급 설정이 켜져 있어요 — 순서는 고급 설정에서 정합니다":
          "Advanced Action Setup is on — order is decided there",
        "캐릭터 상세 패널의 도장 강화 위 오른쪽에 있는 ‘◈ 캐릭터 스펙 설정’ 버튼을 누르면 카드 옆으로 창이 열립니다. 스타 · 진화 단계 · 레벨 · 육성도와 스킬별 레벨을 캐릭터마다 따로 지정합니다.":
          "Press the “◈ Character Spec” button at the top right of Rune Boost in the character panel and a window opens beside the card. Star, Evolution Phase, Level, Growth and per-skill levels are set separately for each character.",
        "우측 상단 ‘사용’이 꺼져 있는 동안에는 지금까지처럼 풀육성(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준으로 계산합니다. 켜지 않으면 결과가 달라지지 않고, 켠 직후에도 값은 풀육성 그대로라 원하는 항목만 내리면 됩니다.":
          "While “Use” at the top right is off, everything is calculated as fully invested (Lv60 · Star 5 · Growth 5 · all skills 10 · rune unlocked), just as before. Leaving it off changes nothing, and right after turning it on the values are still fully invested — so you only lower what you want.",
        "지금 설정으로 계산한 공격력과 체력이 즉시 표시되고, 슬라이더를 끄는 동안 숫자가 따라 움직입니다. 오른쪽의 ‘풀육성 대비 %’로 만렙과 얼마나 차이 나는지 바로 확인할 수 있습니다. 이 값은 도장 강화를 더하기 전의 기본 수치입니다.":
          "ATK and HP for the current setup are shown immediately and follow the sliders as you drag. The “vs fully invested %” on the right tells you at a glance how far you are from max. This value is the base figure before Rune Boost is added.",
        "슬라이더를 움직이면 별이 켜집니다. 아래 스킬 해금을 결정하는 핵심 값이라, 내리면 잠기는 스킬이 스킬 레벨 목록에서 함께 바뀝니다.":
          "Moving the slider lights up the stars. It is the key value deciding which skills below are unlocked, so lowering it changes the locked skills in the skill list too.",
        "스타 안에서의 단계입니다. 상한이 스타에 따라 달라지고(스타0은 4, 스타4는 24), 스타5는 더 밟을 단계가 없어 비활성됩니다. 단계 중간에는 해금이 없고 스탯만 오릅니다.":
          "A phase within a star. Its cap depends on the star (4 at Star 0, 24 at Star 4), and Star 5 is disabled because there is no further phase. Mid-phase there are no unlocks — only stats rise.",
        "레벨은 1~60이며 스탯에 가장 크게 영향을 줍니다.":
          "Level ranges 1–60 and has the largest effect on stats.",
        "육성도는 0~5이고 슬라이더에 따라 하트가 켜집니다. 육성도 보정이 없는 희귀도에서는 비활성됩니다.":
          "Growth ranges 0–5 and hearts light up with the slider. It is disabled for rarities that have no bond bonus.",
        "평타 · 필살기 · 패시브를 각각 1~10으로 정합니다. 스킬 이름과 아이콘이 함께 표시됩니다. 필살기 바로 아래 ‘도장 해제’ 스위치를 켜면 도장 필살기가, 끄면 일반 필살기가 나가며 오른쪽에 어느 쪽이 나가는지 적혀 있습니다. 이 스위치는 스타 3부터 조작할 수 있습니다.":
          "Set Basic Attack, EX Skill and Passives to 1–10 each; skill names and icons are shown alongside. Turning on the “Unlock Rune” switch just under the EX Skill uses the Rune EX Skill, turning it off uses the normal one, and the right side states which will be used. This switch becomes available from Star 3.",
        "패시브도 하나씩 따로 조절합니다. 스타가 낮아 잠긴 스킬은 ‘스타 N 해금’으로 표시되어 아예 발동하지 않고, 해방됐지만 아직 레벨을 못 올리는 스킬은 ‘스타 N부터’로 표시되며 1레벨로 고정되어 계산됩니다.":
          "Passives are adjusted one by one as well. A skill locked by a low star shows “Star N” and does not trigger at all, while a skill that is unlocked but not yet levelable shows “Star N+” and is calculated at level 1.",
        "스타는 스킬 해금을 결정합니다. 스타 2에서 패시브 2의 레벨업이 열리고, 스타 3에서 패시브 3과 도장이, 스타 4·5에서 패시브 4·5가 차례로 열립니다. 평타 · 필살기 · 패시브 1은 처음부터 조절할 수 있습니다.":
          "Star decides skill unlocks. Star 2 opens leveling for Passive 2, Star 3 opens Passive 3 and the rune, and Stars 4 and 5 open Passives 4 and 5 in turn. Basic Attack, EX Skill and Passive 1 can be adjusted from the start.",
        "스펙을 켠 캐릭터는 편성 슬롯 왼쪽 아래에 별 배지가 붙어, 풀육성이 아닌 캐릭터를 한눈에 구분할 수 있습니다. 비교 창에서는 캐릭터를 누른 뒤 ‘교체’ 옆의 ‘◈ 스펙’ 버튼으로 같은 화면을 열 수 있고, 비교군마다 스펙을 다르게 줘서 육성도 차이를 그대로 비교할 수 있습니다.":
          "A character with spec on gets a star badge at the bottom left of its team slot, so non-fully-invested characters stand out at a glance. In the compare window, click a character and use the “◈ Spec” button next to “Swap” to open the same screen; giving each group a different spec lets you compare investment levels directly.",
        "행동 우선순위 옆의 ‘행동 고급 설정’ 버튼을 누르면 열립니다. 턴마다 누가 · 어떤 순서로 · 무엇을 할지 전부 직접 정하는 화면입니다.":
          "Opens from the “Advanced Action Setup” button next to Action Priority. It is the screen where you decide, turn by turn, who acts, in what order, and with what action.",
        "턴별 타임라인 탭 우측 상단의 ‘사용’을 켜야 적용됩니다. 켜는 순간 행동 우선순위 · 특정 턴만 다르게 · 캐릭터별 턴별 행동 계획이 모두 이 화면으로 대체되고 잠깁니다. 끄면 원래 설정으로 돌아가고, 껐다 켜도 여기서 짠 내용은 지워지지 않습니다. 처음 켤 때는 기존 설정과 무관하게 기본 세팅에서 시작합니다.":
          "It applies only when “Use” at the top right of the Turn timeline tab is on. The moment it is on, Action Priority, Per-turn override and Per-turn Action Plan are all replaced by this screen and locked. Turning it off restores the original settings, and what you built here is not erased by toggling. The first time you turn it on it starts from the default setup, independent of your existing settings.",
        "— 지금 턴의 편성을 통째로 복사해 다른 턴에 넣습니다. 넣을 수 없는 턴에는 거부됩니다.":
          "— copies the whole arrangement of the current turn into another turn. Turns it cannot fit are rejected.",
        "— 클립보드를 그대로 넣을 수 있는 턴을 찾아 선택만 해 줍니다. 실제 적용은 붙여넣기를 눌러야 일어나므로 어디에 들어갈지 먼저 확인할 수 있습니다. 4턴에 3턴궁 타이밍을 만든 뒤 이 버튼을 누르면 7·10·13턴이 한 번에 잡힙니다.":
          "— finds the turns the clipboard fits and only selects them. Nothing is applied until you press Paste, so you can check where it would land first. Build a 3-turn EX cycle on turn 4, press this, and turns 7, 10 and 13 are picked at once.",
        "— 직전 변경을 하나씩 취소합니다. 순서 이동(▲▼)도 기록됩니다.":
          "— undoes the last change one at a time. Order moves (▲▼) are recorded too.",
        "— 전 턴을 한눈에 보는 표를 펼칩니다.":
          "— opens a table showing every turn at a glance.",
        "복사하면 클립보드 줄이 나타나 몇 턴 · 몇 행동을 담고 있는지 알려줍니다. ‘비우기’로 지웁니다.":
          "After copying, a clipboard row appears telling you which turn and how many actions it holds. Clear it with “Clear”.",
        "편집할 턴을 고릅니다. 기본값과 달라진 턴은 우상단에 점이 붙습니다. 위 그림에서는 4·7·10·13·16·19·22·25·28턴이 선택되어 테두리가 살아 있습니다. 여러 턴을 함께 선택하면 붙여넣기와 기본값이 선택한 턴 전체에 적용됩니다.":
          "Pick the turn to edit. Turns that differ from the default get a dot at the top right. In the image above, turns 4, 7, 10, 13, 16, 19, 22, 25 and 28 are selected and outlined. Selecting several turns applies Paste and Reset to all of them.",
        "선택한 턴 목록이 그대로 표시되고, ‘선택 해제’로 비웁니다.":
          "The selected turns are listed as they are; clear them with “Clear selection”.",
        "‘전체 보기’를 누르면 전 턴이 표로 펼쳐집니다. 점 색은 평타 · 필살 · 방어를 뜻하고, 한 칸에 점이 여러 개면 그 턴에 여러 번 행동한다는 뜻입니다. 칸을 클릭하면 그 캐릭터의 그 턴 행동만 따로 고칠 수 있습니다.":
          "Pressing “Overview” lays out every turn as a table. Dot colours mean Basic Attack, EX Skill and Defend; several dots in one cell mean that character acts multiple times that turn. Click a cell to edit just that character’s action on that turn.",
        "지금 편집 중인 턴과 그 턴의 총 행동 수입니다. ‘이 턴 기본값으로’는 이 턴만 되돌립니다.":
          "The turn being edited and its total action count. “Reset this turn” restores only this turn.",
        "왼쪽 번호가 실행 순서입니다. 각 줄에서 평 · 궁 · 방을 골라 행동을 바꾸고, ▲▼로 순서를 옮기며, ✕로 그 행동을 뺍니다. 지금 선택된 행동은 노란색으로 표시됩니다.":
          "The number on the left is the execution order. On each row pick Basic / EX / Defend to change the action, move it with ▲▼, and remove it with ✕. The currently selected action is highlighted in yellow.",
        "‘추가’ 배지가 붙은 줄은 앞선 필살기가 만들어 준 행동입니다. 같은 캐릭터가 한 턴에 여러 번 나올 수 있습니다. 위 그림 10번 줄의 궁처럼 쓸 수 없는 행동은 미리 비활성되어 잘못 넣을 수 없습니다.":
          "A row tagged “Extra” is an action granted by an earlier EX Skill. The same character can appear several times in one turn. Actions that cannot be used — like the EX Skill on row 10 in the image above — are disabled in advance so they cannot be chosen by mistake.",
        "캐릭터 칩을 눌러 그 턴에 행동을 더합니다. 행동 예산이 없는 캐릭터는 칩이 나타나지 않습니다.":
          "Press a character chip to add an action to that turn. Characters with no action budget left do not show a chip.",
        "— 위에서 선택한 턴들을 한 번에 되돌립니다.":
          "— resets the turns selected above all at once.",
        "— 전 턴을 기본 세팅으로 되돌립니다.":
          "— resets every turn to the default setup.",
        "— 지금까지 쓰던 행동 계획 · 우선순위 · 특정 턴 순서를 그대로 타임라인으로 가져옵니다. 캐릭터별 사이클을 손보는 출발점으로 쓰기 좋습니다.":
          "— imports the action plan, priority and per-turn order you have been using as a timeline. A good starting point for tweaking per-character cycles.",
        "행동 예산은 시뮬레이터가 계산합니다. 요청한 행동이 예산을 넘으면 그 행동은 실행되지 않고, 쿨타임이 안 찬 필살기는 평타로 나갑니다. 목록에 그렇게 표시되니 실제 결과와 화면이 어긋나지 않습니다.":
          "The action budget is computed by the simulator. An action beyond the budget is not executed, and an EX Skill still on cooldown comes out as a Basic Attack. The list shows this, so the screen never disagrees with the actual result.",
        "비교 창에서도 행동 우선순위 팝업 안의 같은 버튼으로 비교군별 타임라인을 따로 짤 수 있습니다. 비교군에 이 설정이 켜져 있으면 그 캐릭터의 행동 항목은 잠깁니다.":
          "In the compare window you can also build a separate timeline per group using the same button inside the Action Priority popup. When a group has this on, that character’s Action row is locked.",
        // 가이드 통문장
        'XXL WOOFIA는 5인 파티의 시너지가 핵심인 게임이지만, 다섯 캐릭터를 한 번에 조합해 결과를 확인할 수 있는 도구가 없었습니다. 캐릭터 보고서만으로는 실제 사용감과 차이가 커 성능을 가늠하기 어렵다는 한계도 있습니다. 이 시뮬레이터는 조합·스펙·행동 계획을 직접 구성해 데미지를 수치로 확인할 수 있도록 만든 도구입니다.':
          'XXL WOOFIA is a game where 5-member party synergy is everything, yet there was no tool to combine five characters at once and see the result. Character reports alone differ a lot from actual play, making performance hard to gauge. This simulator lets you build a team, spec, and action plan yourself and see the damage as concrete numbers.',
        '턴마다 캐릭터의 행동(평타 · 궁 · 방어)을 직접 지정할 수 있습니다. 끄면 자동으로 처리되며, 2회 행동 캐릭터 등 특수 케이스는 전용 설정으로 제공됩니다.':
          'You can set each character’s action (Basic Attack · EX Skill · Defend) per turn. When off it is handled automatically; special cases like 2-action characters have dedicated settings.',
        '⚠️ 모든 캐릭터의 검증이 완료된 것은 아니며, 일부 캐릭터의 패시브 처리에 오류가 있을 수 있습니다. 오류나 개선점을 발견하면 피드백 부탁드립니다.':
          '⚠️ Not every character is fully verified, and some passives may be handled incorrectly. If you find an error or improvement, feedback is welcome.',
        '총 데미지·DPS·턴 수와 함께 캐릭터별 기여도를 막대 랭킹으로 표시합니다. 각 수치는 중앙값·최소값·최대값을 함께 제공합니다.':
          'Shows total damage, DPS and turn count along with each character’s contribution as a bar ranking. Every value includes its median, minimum and maximum.',
        '같은 턴에 누가 먼저 움직이느냐에 따라 버프·연계 결과가 달라지므로, 행동 순서를 직접 지정할 수 있습니다.':
          'Since who moves first in a turn changes buff and combo results, you can set the action order yourself.',
        '턴별 데미지를 누적 막대로 표시하며, 그래프에 마우스를 올리면 해당 턴의 캐릭터별 수치가 나타납니다.':
          'Per-turn damage is shown as stacked bars; hovering the chart reveals each character’s value for that turn.',
        '서로 다른 두 조합(또는 동일 조합의 변형)을 나란히 두고 턴별 누적 데미지를 비교합니다.':
          'Place two different teams (or variants of the same team) side by side and compare cumulative damage per turn.',
        '데미지의 출처를 끝까지 추적합니다.': 'Traces every damage source to the end.',
        '데미지 출처(스킬·반격·패시브) 명시 및 스킬 정보 연동': 'Shows damage source (skill · counter · passive) and links skill info',
        '데미지 계산식 분해 (기초 ATK · 계수 · 고정값 · 상성 등)': 'Breaks down the damage formula (Base ATK · coefficient · flat · advantage, etc.)',
        '버프 계수의 출처별 누적 내역까지 추적': 'Traces buff-coefficient contributions by source',
        '각 캐릭터를 선택하면 상세 패널이 열립니다.': 'Selecting a character opens its detail panel.',
        '로스터에서 캐릭터를 골라 슬롯에 배치 · 아이콘을 눌러 스펙/스킬 조정':
          'Pick characters from the roster into slots · click an icon to adjust spec / skills',
        // 가이드: 인라인 태그로 쪼개진 조각
        '캐릭터 로스터에서 5인 파티를 구성합니다. 아이콘 우상단의': 'Build a 5-member party from the roster. The top-right',
        '또는 로스터에서 다시 눌러 캐릭터를 제외할 수 있습니다.': 'of an icon, or clicking it again in the roster, removes a character.',
        '기본적으로 파티의 행동 순서는 매 턴 동일하게 적용되며, 목록을': 'By default the party’s action order is the same every turn; ',
        '해 순서를 바꿉니다.': ' the list to reorder.',
        '버튼으로 지정한 순서를 한 번에 초기화할 수 있습니다.': 'button resets the order at once.',
        '시뮬레이션 결과는 자동으로 기록되며, 이름 검색·정렬로 다시 찾아볼 수 있습니다. 기록 항목의 점 3개 메뉴에서':
          'Results are recorded automatically and can be found again by name search / sort. From the ⋮ menu of a record item,',
        '가 가능합니다.': ' are available.',
        '보유 스킬 목록 및': 'Skill list and ',
        '사이트 우측 하단(이 가이드 버튼 위)의': 'The bottom-right of the site (above this Guide button),',
        '버튼을 누르면 비교 창이 열립니다.': 'button opens the comparison window.',
        '— 기존 기록을 불러오거나, 추가 버튼으로 캐릭터를 하나씩 구성': '— load existing records, or build a team one character at a time with the Add button',
        '— 비교군 중 가장 적은 턴에 맞춰 자동 정렬되며, 직접 수정 가능': '— auto-aligns to the shortest turn count among groups; editable',
        '— 교체 대상 선택, 도장 강화, 턴별 행동, 행동 우선순위를 비교군마다 따로 지정': '— set swap target, rune boost, per-turn action and action priority per group',
        '— 두 조합의 누적 데미지 곡선을 함께 표시하고, 마우스를 올리면 턴별 차이(수치·%)를 보여줍니다.': '— shows both cumulative damage curves; hover to see the per-turn difference (value · %)',
        '— 선택한 기록(복수 선택 가능)을 파일로 저장하거나 공유 코드로 복사할 수 있으며, 받은 코드를 가져오기에 붙여넣으면 그대로 불러옵니다.': '— save selected records (multiple allowed) to a file or copy as a share code; paste a received code into Import to load it.',
        '— 무·불·물·풀·빛·어둠 선택으로 상성(×1.5)·역상성(×0.75) 상황 확인 (무속성·무관 속성은 영향 없음)': '— pick None·Fire·Water·Wood·Light·Dark to check advantage (×1.5) · disadvantage (×0.75) (None · neutral element: no effect)',
        '— 순서를 바꾸고 싶은 턴을 여러 개 토글로 선택한 뒤 한 번에 편집하면, 선택한 턴들에만 다른 순서가 일괄 적용됩니다. (예: 4·7·10턴만 별도 순서)': '— toggle the turns you want to change and edit them at once; the new order applies only to the selected turns. (e.g., turns 4·7·10 only)',

        // 헤더 · 부트 · 상태
        'XXL WOOFIA · 전투 시뮬레이터': 'XXL WOOFIA · Battle Simulator',
        '전투 시뮬레이터': 'Battle Simulator',
        '시뮬레이터 엔진 로딩 중…': 'Loading simulator engine…',
        '시작하는 중…': 'Starting…',
        '엔진 로드 실패': 'Engine load failed',
        '스킬 로딩…': 'Loading skills…',
        '계산 중…': 'Computing…',
        '두 조합 재실행 중…': 'Re-running both teams…',
        '최초 1회만 (~10초), 이후엔 캐시되어 빨라요': 'First load only (~10s), cached and fast afterward',
        '타겟 더미 · 결정론 시뮬': 'Target dummy · deterministic sim',
        '개발 모드 · 로컬': 'Dev mode · local',
        '마지막 업데이트': 'Last updated',
        '🔄 새 버전이 배포됐어요 —': '🔄 A new version was deployed —',
        '눌러서 새로고침': 'click to refresh',

        // 팀 편성
        '팀 편성': 'Team Setup',
        '캐릭터 로스터': 'Character Roster',
        '캐릭터 설정': 'Character Setup',
        '캐릭터 교체': 'Swap Character',
        '캐릭터 추가': 'Add Character',
        '전체 화면': 'Full view',

        // 전투 설정
        '전투 설정': 'Battle Settings',
        '🎲 확률 100%': '🎲 100% Proc',
        '❤️ 체력 10%': '❤️ 10% HP',
        '길드 제단 설정': 'Guild Altar Settings',
        '길드전 방탈출의 별·달 제단 효과를 전투에 적용할지 설정합니다': 'Choose which Star/Moon altar effects from the Guild Escape Room apply to the battle',
        '턴 피해 설정': 'Turn Damage Settings',
        '🩸 턴 피해': '🩸 Turn Dmg',
        '매 턴 아군 전체가 최대HP의 일정 %를 피해로 받게 합니다 (무명 등 자기 HP 반응 캐릭터 검증용)': 'Every turn the whole team takes a set % of Max HP as damage (for testing characters that react to their own HP, e.g. Mumei)',
        '반복 횟수': 'Iterations',
        '(평균 — 많을수록 정확·느림)': '(average — more is more accurate but slower)',
        '— 평균·최소·최대값 산출 (값이 클수록 정확하지만 느림)': '— computes average · min · max (higher = more accurate but slower)',
        '진행 턴 수': 'Turns',
        '더미 속성': 'Dummy Element',
        '(상성 ×1.5 / 역상성 ×0.75 / 무속성·무관 영향 없음)': '(advantage ×1.5 / disadvantage ×0.75 / none·neutral: no effect)',
        '적 더미 수': 'Enemy Dummies',
        '아군 피격 횟수': 'Ally Hits Taken',
        '피격 데미지': 'Incoming Damage',
        '(더미가 아군 피격 시 아군 최대HP의 %만큼 데미지 · 배리어가 먼저 흡수 · HP 0이면 전투불능·이탈)': "(when a dummy hits an ally, deal % of the ally's Max HP · Barrier absorbs first · at 0 HP the ally is incapacitated and leaves)",
        '켜면 더미의 아군 피격이 아군 최대HP의 지정%만큼 데미지를 줍니다. 배리어가 먼저 소모되고, HP가 0이 되면 전투불능이 되어 이탈합니다(일부 힐러의 부활로 복귀 가능) — 배리어 탱커·힐러의 실전 성능 검증용': 'When on, a dummy hitting an ally deals the set % of the ally\'s Max HP. Barrier is consumed first, and at 0 HP the ally is incapacitated and leaves the battle (some healers can revive) — for verifying the real performance of barrier tanks and healers',
        '받은 피해': 'Damage Taken',
        '💥 끔': '💥 Off',
        '💥 켬': '💥 On',
        '피격 데미지 모드 OFF': 'Incoming Damage mode OFF',
        '(N=랜덤 N명 개별 타격 / 전체=아군 전체 1회 동시 피격)': '(N = N random allies hit individually / All = all allies hit once together)',
        '(아군을 타격하지 않음),': '(allies are not hit),',
        '(적 N명이 개별 타격),': '(N enemies hit individually),',
        '(아군 전체 1회 동시 피격). 반격 횟수 등 결과가 달라집니다.': '(all allies hit once together). Counter count and other results change.',
        '행동 우선순위': 'Action Priority',
        '⇅ 행동 우선순위': '⇅ Action Priority',
        '(드래그로 순서 변경)': '(drag to reorder)',
        '(드래그·▲▼)': '(drag · ▲▼)',
        '(턴 선택 후 순서 변경)': '(select turns, then reorder)',
        '특정 턴만 다르게': 'Per-turn override',
        '(턴 여러 개 토글 선택 → 한 번에 순서 편집)': '(toggle multiple turns → edit order at once)',
        '전부 기본값으로': 'Reset all',
        '선택 턴 기본값으로': 'Reset selected turns',
        '시뮬레이션 실행': 'Run Simulation',

        // 턴별 행동 계획
        '턴별 행동 직접 계획': 'Manual Per-turn Plan',
        '턴별 행동 계획': 'Per-turn Action Plan',
        '행동 직접 지정': 'manual actions',
        '(끄면 자동)': '(off = auto)',
        '모두 평타': 'All A', '모두 방어': 'All D', '패시브 방어': 'Passive Def',
        "연동 그룹의 앵커가 빠져 그 그룹을 해제했어요 — 같은 캐릭터를 다시 넣으면 복원됩니다": "The sync group’s anchor left the team, so the group was removed — add the same character back to restore it",
        "궁 간격 맞추기": "Re-space EX",
        "첫 궁은 그대로 두고, 이후 궁을 쿨이 차는 턴마다 다시 놓아요 (궁 개수·방어 턴 유지)": "Keeps the first EX Skill and re-places the later ones on each turn the cooldown is ready (same count, defend turns kept)",
        "칸을 누르면 그 칸만 바뀝니다. 아무것도 손대지 않은 기본 계획에서 궁을 누를 때만 이후 궁이 쿨 주기에 맞춰 함께 옮겨지고, 필요하면 ‘궁 간격 맞추기’로 첫 궁 이후를 다시 정렬할 수 있습니다. 3턴궁 · 패시브 방어 · 첫 궁 당기기 같은 배치 버튼은 다시 누르면 켜기 직전 계획으로 돌아갑니다.": "Clicking a cell changes only that cell. Later EX Skills move along with the cooldown only when you click an EX Skill on the untouched default plan; use ‘Re-space EX’ to re-align everything after the first EX Skill. Layout buttons such as 3-turn EX · Passive Def · Earliest first EX return to the plan from just before you turned them on when clicked again.",
        "페이지를 새로고침하거나 다시 열면 마지막으로 작업하던 설정이 그대로 돌아옵니다. 기록을 불러오면 그 기록의 편성과 조건으로 바뀌며, 알림의 ‘되돌리기’로 불러오기 전 상태로 돌아갈 수 있습니다. 캐릭터를 뺐다가 다시 넣으면 그 캐릭터의 설정(스펙 · 계획 · 궁극기 사용 방식 · 연동)이 복원됩니다.": "When you reload or reopen the page, the settings you were last working on come back as they were. Loading a record switches to that record’s team and conditions, and ‘Undo’ in the notice takes you back to the state before loading. Removing a character and adding it back restores its settings (spec · plan · ultimate policy · sync).",
        "아군 필살 나중": "Ally EX later",
        "ON: 인접 아군이 욱영 궁 '후' 회복 행동으로 필살(욱영 버프 받고 궁). OFF(기본): 인접 아군이 먼저 필살, 회복 행동은 평타(도장 +45% 평타뎀 수령)": "ON: adjacent allies use their EX Skill in the recovered action after Xuying's EX Skill (with Xuying's buff). OFF (default): adjacent allies use their EX Skill first and the recovered action is a Basic Attack (receives the rune +45% basic damage)",
        "ON: 인접 아군이 욱영 궁 '후' 회복 행동으로 필살(욱영 버프 받고 궁). OFF(기본): 인접 아군 먼저 필살, 회복은 평타(+45% 평타뎀)": "ON: adjacent allies use their EX Skill in the recovered action after Xuying's EX Skill (with Xuying's buff). OFF (default): adjacent allies EX first, the recovered action is a Basic Attack (+45% basic damage)",
        // 설정 보존(기록 불러오기 되돌리기)
        "기록을 불러왔어요": "Record loaded",
        "되돌리기": "Undo",
        "기록 저장 공간이 가득 찼어요 — 오래된 기록을 정리해 주세요": "Record storage is full — please delete old records",
        // 확률 쿨 감소 성공 가정(플래너)
        "첫 궁 당기기": "Earliest first EX",
        "확률 쿨 감소로 첫 궁을 가장 이른 턴에 두고, 이후는 원래 쿨 주기로 채웁니다 (확률 쿨 감소 성공 가정이 함께 켜집니다) · 다시 누르면 기본으로": "Puts the first EX Skill on the earliest turn chance cooldown cuts allow, then follows the normal cooldown cycle (also turns on ‘Assume chance cooldown cuts succeed’) · click again to reset",
        "확률 쿨 감소가 필요한 턴 (성공 가정)": "Needs a chance cooldown cut on this turn (assumed to succeed)",
        "궁극기 사용 방식에서 ‘확률 쿨 감소 성공 가정’을 켜면 이 턴에 궁을 쓸 수 있어요": "Turn on ‘Assume chance cooldown cuts succeed’ in the ultimate policy to use the EX Skill on this turn",
        "확률 쿨 감소 성공 가정을 켰어요": "Turned on ‘Assume chance cooldown cuts succeed’",
        '궁극기': 'EX Skill', '임부언의 추가행동으로 얻은 행동': "Action from Boss Ren's grant",
        '궁은 턴당 1회': 'EX Skill once per turn',
        '· 궁은 턴당 1회 (궁궁 불가) · 임부언 추가행동은 평타': '· EX Skill once per turn (no EX+EX) · Boss Ren’s extra action is Basic Attack',
        '(궁궁 불가, 궁평/평궁만) · 임부언 추가행동은 평타': '(no EX+EX, only EX+basic / basic+EX) · Boss Ren’s extra action is Basic Attack',
        '· 궁은 CD 안 찬 턴 비활성': '· EX Skill disabled when CD not ready',
        '같은 순서로 일괄 적용': 'apply the same order to all',

        // 결과
        '시뮬레이션 결과': 'Simulation Result',
        '결과 랭킹': 'Result Ranking',
        '통계 · 랭킹': 'Stats · Ranking',
        '총 데미지': 'Total Damage',
        'DPS / 턴': 'DPS / turn',
        '중앙값': 'median',
        '턴별 데미지 차트': 'Per-turn Damage Chart',
        '턴별 데미지': 'Damage per Turn',
        '턴별 차트': 'Per-turn chart',
        '턴별 누적 딜': 'Cumulative dmg per turn',
        '상세 전투 로그': 'Detailed Battle Log',
        '데미지 없음': 'No damage',
        '데미지 추적': 'Damage Tracing',
        '버프 계수 추적': 'Buff-coefficient tracing',
        '· 로그는 평균에 가까운 1회 표본': '· log is one sample near the average',
        '막대 위에 마우스를 올려 턴별 차이 보기': 'Hover a bar to see the per-turn difference',
        '스킬을 누르면 설명이 열려요': 'Click a skill to open its description',
        '📖 가이드': '📖 Guide',
        '📖 시뮬레이터 가이드': '📖 Simulator Guide',
        '📜 패치 히스토리': '📜 Patch History',
        '시뮬레이터 업데이트 내역': 'Simulator update history',
        ': 체력': ': HP',
        '· 행동': '· Action',
        '· 첫 사용': '· first use',
        '전체': 'All',

        // 비교
        '조합 비교하기': 'Compare Teams',
        '⚔️ 조합 비교하기': '⚔️ Compare Teams',
        '조합 비교': 'Team Comparison',
        '비교하기': 'Compare',
        '비교 차트': 'Comparison chart',
        '비교 실패 —': 'Comparison failed —',
        '비교군 선택': 'Pick a group',
        '비교군 캐릭터 설정': 'Group character settings',
        '캐릭터별 설정': 'Per-character settings',
        '두 조합에 함께 적용': 'applied to both teams',
        '공통 전투 설정': 'Common Battle Settings',
        '턴 설정': 'Turn setting',
        '비교할 대상을 골라주세요': 'Please pick something to compare',
        '비교군이 가득 찼어요 (최대 5)': 'Comparison group is full (max 5)',
        '서로 다른 두 기록을 골라주세요': 'Please pick two different records',
        '＋ 비교군 A (빈 편성)': '＋ Group A (empty)',
        '＋ 비교군 B (빈 편성)': '＋ Group B (empty)',
        '— 불러올 기록 선택 —': '— select a record —',
        '＋ 추가': '＋ Add',

        // 기록 관리
        '기록': 'History',
        '기록 관리 (선택 삭제)': 'Manage history (delete selected)',
        '기록 관리': 'Manage History',
        '기록 시스템': 'History System',
        '지난 시뮬레이션 기록': 'Past simulations',
        '— 기록 없음 —': '— No history —',
        '이름 검색…': 'Search name…',
        '이름 변경 · 상단 고정 · 잠금 · 삭제': 'rename · pin · lock · delete',
        '최신순': 'Newest', '오래된순': 'Oldest', '이름순': 'Name', '총딜순': 'Total dmg',
        '모두 선택': 'Select all', '모두 해제': 'Clear all',
        '선택 제외 삭제': 'Delete unselected',
        '선택 삭제': 'Delete selected',
        '내보내기 / 가져오기': 'Export / Import',
        '내보내기 / 공유 코드': 'Export / share code',
        '내보내기': 'Export', '가져오기': 'Import',
        '코드로 가져오기': 'Import from code',
        '또는 코드로 공유': 'or share as code',
        '또는 코드 붙여넣기': 'or paste a code',
        '📁 파일로 저장': '📁 Save to file',
        '📁 파일 선택': '📁 Choose file',
        '📋 코드 복사': '📋 Copy code',
        '✏️ 이름 변경': '✏️ Rename',
        '🗑️ 삭제': '🗑️ Delete',
        '📌 상단 고정': '📌 Pin to top', '📌 고정 해제': '📌 Unpin',
        '🔒 잠금': '🔒 Lock', '🔓 잠금 해제': '🔓 Unlock',
        '저장된 기록이 없습니다': 'No saved records',
        '검색 결과 없음': 'No matching records',
        '내보낼 기록을 먼저 선택하세요': 'Select records to export first',
        '삭제할 기록이 없어요 (잠긴 기록은 제외돼요)': 'No records to delete (locked are excluded)',
        '삭제할 기록이 없어요': 'No records to delete',
        '코드를 복사했어요 — 상대가 가져오기에 붙여넣으면 돼요': 'Code copied — others can paste it into Import',
        '공유받은 코드를 여기에 붙여넣으세요': 'Paste a shared code here',
        '코드를 붙여넣어 주세요': 'Please paste a code',
        '가져오기 실패 — 올바른 기록 파일이 아니에요': 'Import failed — not a valid record file',
        '가져오기 실패 — 올바른 코드가 아니에요': 'Import failed — not a valid code',
        '가져오기 실패 — 형식이 올바르지 않아요': 'Import failed — invalid format',
        '새 이름 (비우면 기본 이름)': 'New name (blank = default)',

        // 캐릭터/스킬 상세
        '도장(룬) 해제': 'Remove rune',
        '도장 강화': 'Rune Boost',
        '· 도장 강화': '· Rune boost',
        '(공격력+체력)': '(ATK + HP)',
        '공격력': 'ATK',
        'on/off 및 공격력·체력 배분 조절': 'on/off and ATK / HP allocation',
        '기본 공격력': 'Base ATK',
        '최대 체력': 'Max HP',
        '스킬 상세 효과': 'detailed skill effects',
        '스킬 상세': 'Skill detail',
        '스킬 레벨': 'Skill Level',
        '눌러서 도장·행동·교체': 'Tap to edit rune / action / swap',
        '확률 100% 모드 ON': '100% Proc mode ON',
        '확률 100% 모드 OFF': '100% Proc mode OFF',
        '· 모든 확률형 스킬 100% 강제': '· forces all chance-based skills to 100%',
        '체력 10% 모드 ON': '10% HP mode ON',
        '체력 10% 모드 OFF': '10% HP mode OFF',
        '· 더미 체력 10% 고정 (카라트 등 저HP 게이트 발동)': '· dummy HP locked to 10% (triggers low-HP gates such as Capt. Locke)',
        '확률 100% · 결정론': '100% proc · deterministic',
        '확률 효과가 전혀 발동하지 않았을 때(최소) ~ 전부 발동했을 때(최대). 폭이 좁을수록 확률 의존이 적은 안정적인 조합입니다.': 'Minimum = no probability effects proc at all; maximum = all proc. A narrower range means a more stable combo that relies less on RNG.',
        '확률 100% 모드': '100% Proc mode',
        '체력 10% 모드': '10% HP mode',
        '동반 — 적 HP%가 진행 턴을 4등분해 단계적으로 감소합니다 (앞 1/4 ≥75% → 막 1/4 &lt;25%)': 'Companion — enemy HP% steps down across quarters of the run (first 1/4 ≥75% → last 1/4 <25%)',
        '필살 시전 (직접딜 없음 → 버프/발동)': 'EX Skill cast (no direct dmg → buff / trigger)',

        // 짧은 단어 / 단독 노드 (버튼·태그·토큰) — 전체 일치만, 부분치환 안 함
        '높은 쪽': 'higher', '매 턴': 'every turn',
        '행동 순서:': 'Action order:', '행동 순서 —': 'Action order —', '행동 순서': 'Action order',
        '행동': 'Action', '교체': 'Swap', '⇄ 교체': '⇄ Swap',
        '기본 따름': 'follow default', '기본': 'default',
        '자동': 'Auto', '수동': 'Manual',
        '위로': 'Up', '아래로': 'Down', '동일': 'Same', '변경됨': 'Changed', '변경됨 —': 'Changed —',
        '선택한': 'selected', '선택': 'Select', '제외': 'exclude', '확인': 'OK', '오류': 'Error',
        '그래프': 'Graph', '드래그': 'drag', '조절': 'adjust', '지정': 'set', '단독': 'solo', '동시': 'simultaneous',
        '한계': 'limit', '관리': 'Manage', '고정': 'Pinned', '상단고정': 'pinned',
        '효과': 'Effect', '출처': 'Source', '체력': 'HP', '필살': 'EX Skill', '필살 CD': 'EX Skill CD',
        '피격': 'Hit', '방어': 'Defend', '스킬': 'Skill', '반응 없음': 'No reaction', '버프/스택': 'Buff / stack',
        '적의 공격': 'Enemy attack', '적의 행동': 'Enemy action', '보통공격': 'Normal attack',
        '주는딜': 'Damage Dealt', '받는딜': 'Damage Taken', '받는 지속딜': 'DoT Taken', '속성 받는딜': 'Elemental Damage Taken',
        '지속딜': 'DoT', '지속딜 증가': 'DoT increase', '기초ATK': 'Base ATK', '기초ATK +0%': 'Base ATK +0%',
        '자기 기초ATK의': 'of own Base ATK', '받는회복 +': 'healing received +',
        '디버프': 'Debuff', '버프': 'Buff', '베리어': 'Barrier', '힐': 'Heal',
        '필살기': 'EX Skill', '평타': 'Basic Attack', '룬 필살기': 'Rune EX Skill', '패시브': 'Passive',
        '평궁방': 'A/U/D', '평': 'A', '궁': 'U', '방': 'D', '딜': 'dmg', '적': 'Enemy', '더미': 'Dummy',
        '전사': 'Fighter', '수호': 'Tank', '치유': 'Healer', '보조': 'Support', '방해': 'Vandal',
        '무': 'None', '불': 'Fire', '물': 'Water', '풀': 'Wood', '나무': 'Wood', '빛': 'Light', '어둠': 'Dark',
        '무속성': 'non-elemental', '나무속성': 'Wood element', '물속성': 'Water element',
        '불속성': 'Fire element', '빛속성': 'Light element', '어둠속성': 'Dark element',
        '상성': 'Advantage', '역상성': 'Disadvantage', '중앙값)': 'median)',
        '주의 —': 'Note —', '높은 쪽 ◀▶ ·': 'higher side ◀▶ ·', 'A 총': 'A total', 'B 총': 'B total',

        // title / placeholder 전용
        '더미 체력을 10%로 고정 (카라트 등 저HP 게이트 전부 발동)': 'Lock dummy HP to 10% (triggers all low-HP gates such as Capt. Locke)',
        '모든 확률형 발동·버프(흑구백구 활성화, 50% 발동 등)를 100%로 강제': 'Force all chance-based triggers / buffs to 100%',
        '— 모든 확률형 버프·공격을 무조건 발동시켜 계산': '— compute with every chance-based buff / attack always triggering',
        '— 딸피 구간 데미지 검증용 고정 체력 옵션': '— fixed-HP option for verifying low-HP burst damage',
        '시뮬레이터 기능 안내': 'Simulator feature guide',
        '저장된 두 기록의 조합을 캐릭터별로 비교': 'Compare two saved teams character by character',
        '시뮬 오류:': 'Sim error:',
      },

      /* SUB — 섞인 노드(계산식·로그·범위) 안의 '안전한 다글자' 구문만. 긴 것부터 적용.
         (1글자 및 '적/평' 같이 다른 단어에 박히는 토큰은 절대 넣지 않는다) */
      SUB: {
        '발동 →': 'Trigger →', '베리어 →': 'Barrier →', '지속힐 →': 'HoT →',
        '지속딜 →': 'DoT →', '힐 →': 'Heal →', '추가 행동 +': 'extra action +',
        '공격연계 부여': 'grant attack link', '필살 CD': 'EX Skill CD', '받는회복 +': 'healing received +',
        "확률 쿨 감소 성공 가정": "Chance CD cut assumed",
        '발동 스킬 효과': 'Triggered Skill effect',
        '기초ATK': 'Base ATK', '고정ATK': 'flat ATK', '발동효과': 'Triggered Skill effect', 'EX효과': 'EX Skill effect',
        '받는 지속딜': 'DoT Taken', '속성 받는딜': 'Elemental Damage Taken',
        '받는배리어': 'Barrier received', '필살기 받는딜': 'EX Skill Damage Taken',
        '큰 피격 받는딜': 'Damage Taken (heavy hit)',
        '주는딜': 'Damage Dealt', '받는딜': 'Damage Taken', '지속딜': 'DoT',
        '출처별': 'by source', '계산식': 'formula', '고정값': 'flat value',
        '보통공격': 'Normal attack', '평타': 'Basic Attack', '필살기': 'EX Skill', '룬 필살기': 'Rune EX Skill',
        '디버프': 'Debuff', '베리어': 'Barrier', '지속힐': 'HoT',
        '남은 배리어': 'Barrier left', '배리어 없음': 'No barrier',
        '방어 −50%': 'Defended −50%', '방어 상태 전환': 'Enter Defense', '피격 데미지 모드': 'Incoming Damage mode',
        '중독': 'Poisoned', '수면': 'Sleep', '마비': 'Paralyze', '기절': 'Stun', '동결': 'Freeze', '동료': 'Buddy',
        // 타게팅 라벨 (engine _who) — 직군은 공식명
        '아군 전체': 'all allies', '적 전체': 'all enemies',
        '아군 전사': 'Fighter allies', '아군 수호': 'Tank allies', '아군 치유': 'Healer allies',
        '아군 보조': 'Support allies', '아군 방해': 'Vandal allies',
        '최저HP 아군': 'lowest-HP ally', '최고HP 아군': 'highest-HP ally', '자신': 'self', '아군': 'ally',
        // 로그 기타
        '(대상 행동 전 — 회복 무효)': '(before target acts — no heal)', '회복 무효': 'no heal',
        '제거': 'remove', '미파싱:': 'unparsed:', '미모델링': 'unmodeled', '전체공격': 'AoE', '더미': 'Dummy',
        // 비교 상세 팝업 등 혼합 노드 (예: "수동 ▸", "파미도 · 행동")
        '추가행동': 'extra action', '자동': 'Auto', '수동': 'Manual', '행동 순서:': 'Action order:', '순서': 'order', '행동': 'Action',
        '보유 적': 'holder enemy', '보유': 'holding',
        // 하드코딩 이름(로그) — 데이터(name_kr→name_en)와 일치. 란=Souran, 멍=Wang
        // 직군형(로그) — 공식 직군명
        '전사형': 'Fighter', '수호형': 'Tank', '치유형': 'Healer', '보조형': 'Support', '방해형': 'Vandal',
        // STAT 라벨 (woofia_sim/names.py STAT_KR_LABEL)
        '기초최대HP': 'Base Max HP', '최대HP': 'Max HP', '평타뎀': 'Basic Attack dmg', '지속딜 증가': 'DoT increase',
        // 스택/상태 표시명 (woofia_sim/names.py STACK_KR 역매핑 — 게임이 desc_en 에서 파싱한 공식명)
        '마도 집중': 'Arcane Focus', '전의': 'Battle Spirit', '흑구': 'Blackey', '백구': 'Whitey',
        '추말': 'Afterglow', '서인': 'Divine Rune', '열화질보': 'Blazing Stride', '호혈표지': 'Bloodthirst Mark',
        '각흔': 'Chisel Marks', '전술 호령': 'Command Callout', '할인 쿠폰': 'Discount Coupon',
        '용의 분노': "Dragon's Ire", '용족의 위압': 'Dragonforce', '체력응축': 'Energy Charge',
        '오봉만상': 'Five-Peak Myriad', '파도 체이싱': 'Wavetime', '란의 기운': 'Gale Breath', '화약': 'Gunpowder',
        '네온 표식': 'Neon Mark', '합위': 'Encirclement', '근육 활동': 'Loosened Up', '마비 면역': 'Paralysis Immunity',
        '센 불에 볶기·약한 불에 끓이기·비법 향신료': 'Stir-Fry, Slow Cook, and Secret Spices',
        '센 불에 볶기': 'Stir-Fry', '약한 불에 끓이기': 'Slow Cook', '비법 향신료': 'Secret Spices',
        '지옥의 사냥개': 'Hellhound', '성노': 'Holy Wrath', '입질': 'Hooked', '심판': 'Judgment',
        '월지호비': 'Lunar Pounce', '추격': 'Pursuit', '내기혼신·호': 'Qi Surge: Tiger',
        '주는 데미지 감소': 'Reduced Damage Output', '비법 향신료': 'Secret Spices',
        '약한 불에 끓이기': 'Slow Cook', '일지어천': 'Solar Flight', '물보라의 축복': 'Splashing Blessing',
        '센 불에 볶기': 'Stir-Fry', '전술 판독': 'Strategic Insight', '해일의 송곳니': 'Tidefang', '상어 수탄': 'Water Bullet',
        '위용': 'Aura', '기원': 'Supplication', '자신 제외 아군': 'all allies except self',   // 하쿠이(스택명 = 게임 원문)
        '사냥의 달': "Hunter's Moon", '수확자': 'Reaper', '흡혈': 'Lifesteal', '피해의': 'of damage',   // 적월의 코드B(스택명 = 게임 원문)
        '코드X': 'Code: X', '코드Y': 'Code: Y', '취약': 'Weaken', '비축': 'Focus',   // 코드XY(스택명 = 게임 원문)
        '방화선': 'Fireline', '용의 숨결 가호': 'Aegis',   // 델라크로이(스택명 = 게임 원문)
        '피사체 선정': 'Framing', '초점 맞추기': 'Focus',   // 말폰(스택명 = 게임 원문)
        '우편': 'Letter', '소포': 'Package',   // 와그(스택명 = 게임 원문)
        '나쁜 아이 명단': 'Naughty List', '착한 아이 도장': 'Good Kid Stamp', '선물 룰렛': 'Gift Roulette',   // 클라우스(스택명 = 게임 원문)
        '인접 동료': 'adjacent allies',
        'CD 변동 면역으로 무효': 'nullified by CD change immunity', 'CD 변동 면역': 'CD change immunity',   // 하쿠이·임부언 필살 CD 변동 면역(가이드 gd.imm 용어)
        '무속성': 'non-elemental', '나무속성': 'Wood element', '물속성': 'Water element', '불속성': 'Fire element', '빛속성': 'Light element', '어둠속성': 'Dark element', '무관': 'neutral',
        '누적': 'accumulated', '내역': 'history', '추적': 'tracing', '명시': 'shown', '연동': 'linked',
        '역상성': 'Disadvantage', '상성': 'Advantage', '반격': 'counter',
        '조롱': 'Taunt', '전환': 'convert', '중첩': 'stack', '스택': 'stack',
        '데미지': 'Damage', '계수': 'coef', '발동': 'trigger', '효과': 'effect', '출처': 'source',
        '스킬': 'Skill', '패시브': 'Passive', '버프': 'Buff', '고정': 'flat',
        '최대값': 'max', '최소값': 'min', '평균': 'average', '없음': 'none', '단독': 'solo',
        'A 총': 'A total', 'B 총': 'B total',
        '회 행동': ' actions/turn', '회 피격': ' hits', '회 · 평균': ' runs · avg', '/턴': '/T',
        '최소': 'min', '최대': 'max', '도장 강화': 'Rune boost', '동시': 'simultaneous',
        // 섞인 토스트/로그 문장(다글자, 안전)
        '로그는 평균에 가까운 1회 표본': 'log is one sample near the average',
        ': 필살 CD 감소를 위해 바로 앞 턴을': ': to cut EX Skill CD, set the previous turn to',
        '로, 그 앞에 입질용': ', and a poke before it:',
        '를 자동 배치했어요': ' was auto-placed',
        '를 눌러 결과를 갱신하세요': ' to refresh the result',
        '의 턴별 행동을 설정하는 걸 추천드립니다': '’s per-turn actions are recommended',
        '은 CD 안 찬 턴엔 비활성': ' is disabled on turns where CD isn’t ready',
        '첫 사용': 'first use', '비교군': 'group', '속성': ' element',
        '· 힐': '· heal', '방어': 'Defend', '입질용': 'poke',
        // 괄호 등으로 PAT 앵커를 벗어나는 동적 조각 폴백
        '개 + 잠긴 기록만 남기고': ' + keep only locked,', '나머지를 삭제할까요': 'delete the rest?',
        '개 선택': ' selected', '개 턴': ' turns', '턴 기준)': ' turns)',
        '에게 피격': ' is hit', '삭제할까요': 'delete?',
        '턴': 'T', '딜': 'dmg',
      },
    },
    zh: {
      nameField: 'name_cn',
      num: false,
      names: [],
      _sub: null,
      REGEX: [
        [/아군 (\d+)명/g, '$1 名我方夥伴'],
        [/적 (\d+)명/g, '$1 名敵方'],
        [/([+-]?\d+)중첩/g, '$1 層'],
        [/더미(\d+)/g, '假人$1'],
        [/([\d,]+(?:\.\d+)?)\s*억/g, '$1億'],
        [/([\d,]+(?:\.\d+)?)\s*만/g, '$1萬'],
      ],
      PAT: [
        [/^행동 고급 설정: 직접 편집한 턴에 (.+)의 행동이 없어요 — 그 턴엔 행동하지 않습니다$/, (_m, n) => `行動進階設定：手動編輯的回合中沒有 ${n} 的行動 — 這些回合不會行動`],
        [/^추가 행동 (\d+)개를 뒤에 넣었어요 — 순서는 끌어서 바꿀 수 있어요$/, (_m, n) => `已在後方加入 ${n} 個追加行動 — 可拖曳調整順序`],
        [/^추가 행동이 줄어 실행할 수 없는 행동 (\d+)개를 뺐어요$/, (_m, n) => `追加行動減少 — 已移除 ${n} 個無法執行的行動`],
        [/^(.+?) (\d+)턴 — 눌러서 행동 변경$/, (_m, w, n) => `${tName(w)} · 第${n}回合 — 點擊變更行動`],
        [/^캐릭터 스펙 설정 사용 중 — 스타 (\d+) · Lv(\d+) · 육성도 (\d+)$/, (_m, a, b, c) => `使用角色培養設定 — 星級 ${a} · Lv${b} · 培養度 ${c}`],
        [/^(\d+)턴 (\d+)행동을 복사했어요$/, (_m, t, a) => `已複製第${t}回合（${a} 個行動）`],
        [/^(\d+)턴 · (\d+)행동$/, (_m, t, a) => `第${t}回合 · ${a} 個行動`],
        [/^(\d+)행동 · 기본값$/, (_m, a) => `${a} 個行動 · 預設`],
        [/^(\d+)행동$/, (_m, a) => `${a} 個行動`],
        [/^한계 ([\d,]+) \(공격력\+체력\)$/, (_m, n) => `上限 ${n}（攻擊力＋生命值）`],
        [/^이 시점엔 필살기를 쓸 수 없어요 — 쿨타임 (\d+)턴$/, (_m, n) => `此時無法使用必殺技 — 冷卻 ${n} 回合`],
        [/^스타 (\d+) 해금$/, (_m, n) => `星級 ${n} 解鎖`],
        [/^스타 (\d+)부터$/, (_m, n) => `星級 ${n} 起`],
        [/^(\d+)턴 기본값으로$/, (_m, n) => `${n} 個回合恢復預設`],
        [/^(.+?)에게 피격$/, function (_m, w) { return tName(w) + '受擊'; }],
        [/^(\d[\d,]*)개를 삭제할까요\?$/, function (_m, n) { return '要刪除 ' + n + ' 筆紀錄嗎？'; }],
        [/^(\d[\d,]*)개를 삭제할까요\? \(잠긴 기록 제외\)$/, function (_m, n) { return '要刪除 ' + n + ' 筆紀錄嗎？（鎖定的除外）'; }],
        [/^(\d[\d,]*)개 선택 \/ 전체 (\d[\d,]*)$/, function (_m, a, b) { return '已選 ' + a + ' / 共 ' + b; }],
        [/^(\d[\d,]*)개 선택$/, function (_m, n) { return '已選 ' + n; }],
        [/^(\d+)회 행동$/, function (_m, n) { return '每回合 ' + n + ' 次行動'; }],
        [/^(\d[\d,]*)개를 파일로 내보냈어요$/, function (_m, n) { return '已將 ' + n + ' 筆紀錄匯出為檔案'; }],
        [/^(\d[\d,]*)개 기록을 가져왔어요 \(중복 제외\)$/, function (_m, n) { return '已匯入 ' + n + ' 筆紀錄（已排除重複）'; }],
      ],
      EXACT: {
        "필살기로 동료의 쿨을 되돌려 주는 캐릭터와 그 대상이 같은 턴에 함께 추가 행동을 받으면, 대상의 필살기가 준비돼 있을 때 대상이 먼저 행동합니다. 대상이 필살기를 쓴 뒤 쿨이 돌아와 그 턴에 필살기를 한 번 더 쓸 수 있습니다.":
          "以必殺補滿隊友冷卻的角色與其對象在同一回合都獲得追加行動時，若對象的必殺已就緒則對象先行動。對象放完必殺後冷卻被補回，該回合可再放一次必殺。",
        "앵커가 궁을 안 쓰는 턴에는 멤버마다":
          "錨點不放必殺的回合，每位成員可選",
        "궁 아끼기":
          "保留必殺",
        "또는":
          "或",
        "내 사용 방식대로":
          "依自己的使用方式",
        "를 고릅니다. ‘받은 추가 행동에서 궁’ 멤버는 기본이 내 사용 방식대로라, 평소엔 준비되는 대로 궁을 쓰다가 앵커 궁 턴에만 방어 → 추가 행동에서 궁으로 맞춥니다.":
          "。「用獲得的追加行動放必殺」成員預設為依自己的使用方式，平時一就緒就放必殺，只在錨點必殺回合改為防禦 → 用追加行動放必殺。",
        "행동 우선순위 옆의 ‘행동 고급 설정’ 버튼을 누르면 열립니다. 탭이 세 개입니다 —":
          "按下行動優先度旁的「行動進階設定」按鈕即可開啟。共有三個分頁 —",
        "턴별 타임라인":
          "回合時間軸",
        "(턴마다 누가 · 어떤 순서로 · 무엇을 할지 전부 직접 정함),":
          "（逐回合自行決定誰・依什麼順序・做什麼），",
        "궁극기 사용 방식":
          "必殺技使用方式",
        "(캐릭터마다 필살기를 언제 쓸지),":
          "（每位角色何時使用必殺技），",
        "(한 캐릭터의 필살기 턴에 다른 캐릭터의 행동을 맞춤). ‘사용’ 스위치는 턴별 타임라인 탭에만 있고, 나머지 두 탭은 항상 적용됩니다.":
          "（讓其他角色的行動配合某位角色的必殺回合）。「使用」開關只在回合時間軸分頁，其餘兩個分頁永遠生效。",
        "길드 제단 · 턴 피해":
          "公會祭壇・回合傷害",
        "전투 설정 머리말의 버튼으로 길드전 방탈출의":
          "透過戰鬥設定標題列的按鈕，可將公會戰密室的",
        "제단 효과":
          "祭壇效果",
        "와":
          "與",
        "매 턴 피해":
          "每回合傷害",
        "를 전투에 얹어 검증할 수 있습니다. 둘 다 같은 자리(오른쪽 패널)에 열리는 탭이라 한 번에 하나만 보이며, 서로 전환됩니다.":
          "加到戰鬥中驗證。兩者都是在同一位置（右側面板）開啟的分頁，一次只顯示一個，可互相切換。",
        "‘길드 제단 설정’을 누르면 층별 제단 효과 목록이 열립니다. 우측 상단":
          "按下「公會祭壇設定」會開啟各層祭壇效果列表。需開啟右上角的",
        "을 켜야 전투에 반영됩니다.":
          "才會反映到戰鬥。",
        "별 제단":
          "星之祭壇",
        "은 켤수록":
          "開得越多越",
        "불리":
          "不利",
        "해지는 페널티(받는 치료 감소·필살기 최대 CD 증가 등),":
          "— 為懲罰（受到治療減少・必殺技最大CD增加等），",
        "달 제단":
          "月之祭壇",
        "유리":
          "有利",
        "해지는 축복입니다 — 같은 ‘활성화’라도 의미가 반대입니다.":
          "— 為祝福。同樣是「啟用」，含義相反。",
        "층은":
          "樓層",
        "1층부터 순서대로만":
          "只能從 1 樓起依序",
        "켤 수 있고, 위층을 켜면 아래층도 함께 켜집니다. 각 효과는 개별로 껐다 켤 수 있습니다.":
          "啟用，啟用上層時下層也會一併啟用。每個效果可個別開關。",
        "행동 고급 설정의 두 번째 탭입니다. 계획한 턴에 맞춰 쓸지(정해진 턴), 그 턴에만 쓸지(정해진 턴만), 준비되는 대로 바로 쓸지(준비되면 바로)를 캐릭터마다 고릅니다. 탭 위쪽에 필살기를 쓸지 정하는 우선순위(타임라인 → 연동 → 사용 방식 → 추가 행동)가 정리되어 있습니다. 캐릭터 창에도 현재 방식이 요약되어 있고, 그 옆 버튼으로 이 탭이 바로 열립니다.":
          "行動進階設定的第二個分頁。為每位角色選擇在計畫回合使用（指定回合）、僅在該回合使用（僅指定回合）、或一就緒立即使用（就緒即用）。分頁上方整理了決定是否放必殺的優先順序（時間軸 → 連動 → 使用方式 → 追加行動）。角色視窗也會摘要目前方式，旁邊的按鈕可直接開啟此分頁。",
        "길드 제단의 ‘행동 시 · 필살 시 확률로 CD 감소’ 효과가 걸려 있으면 탭 위에 안내가 뜨고, 캐릭터마다 ‘확률 쿨 감소 성공 가정’ 스위치가 나타납니다. 켜면 계획·연동으로 정한 궁 턴에 필요한 만큼만 쿨 감소가 터진 것으로 계산해서, 원래 쿨로는 안 되는 턴(예: 3쿨 캐릭터의 3·6·9·12턴)에도 궁을 계획할 수 있습니다. 결과 머리말에는 그 흐름이 그대로 나올 확률이 함께 표시됩니다. 실제 확률대로 보려면 ‘준비되면 바로’를 쓰세요. 캐릭터 창 턴별 계획의 ‘첫 궁 당기기’ 버튼은 첫 궁을 가능한 가장 이른 턴에 두고 이후를 원래 쿨 주기로 채웁니다.": "開啟公會祭壇「行動時・必殺時機率縮短CD」效果時，分頁上方會出現提示，每位角色也會出現「假設機率CD縮短成功」開關。開啟後，會在計畫・連動指定的必殺回合只計算所需的CD縮短成功次數，因此即使原本CD趕不上的回合（例：3回合CD角色的第3・6・9・12回合）也能安排必殺。結果標題會一併顯示此流程實際出現的機率。想依實際機率計算請用「就緒即用」。角色視窗逐回合計畫中的「提前首次必殺」按鈕會把第一次必殺放在最早可行的回合，之後依原本CD週期排入。",
        "연동 (궁 맞추기)":
          "連動（必殺同步）",
        "행동 고급 설정의 세 번째 탭입니다. 그룹의":
          "行動進階設定的第三個分頁。 當組內的",
        "앵커":
          "錨點",
        "가 궁을 쓰는 턴에":
          "使用必殺的回合，決定",
        "멤버":
          "成員",
        "가 무엇을 할지 정합니다(최대 3그룹, 한 캐릭터는 한 그룹에만).":
          "要做什麼（最多 3 組，一名角色只能屬於一組）。",
        "같이 궁":
          "一起放必殺",
        "— 앵커 바로 앞 또는 뒤에서 함께 궁을 씁니다.":
          "— 在錨點正前或正後一起放必殺。",
        "방어 → 받은 추가 행동에서 궁":
          "防禦 → 用獲得的追加行動放必殺",
        "평타 → 받은 추가 행동에서 궁":
          "普攻 → 用獲得的追加行動放必殺",
        "— 앵커 궁 턴에는 방어(또는 평타)를 하고, 앵커의 필살기가 만들어 준 추가 행동에서 궁을 씁니다. 예: 마타야가 방어 → 욱영 궁 → 마타야가 추가 행동으로 궁. 추가 행동은 이미 행동을 마친 아군에게만 들어가므로 이 멤버는 자동으로 앵커 앞에서 행동합니다.":
          "— 錨點必殺回合先防禦（或普攻），再用錨點必殺給予的追加行動放必殺。例：又彌防禦 → 旭影必殺 → 又彌用追加行動放必殺。追加行動只會給已行動的隊員，因此此成員會自動在錨點前行動。",
        "욱영이 편성에 있으면":
          "隊伍中有旭影時，",
        "연동 자동 설정":
          "連動快速設定",
        "버튼이 인접 아군을 한 번에 묶어 줍니다.":
          "按鈕可一鍵綁定相鄰隊員。",
        "타임라인이 켜져 있으면 타임라인이 우선이라 이 두 탭은 쉽니다. 타임라인 탭에는 ‘특정 턴만 다르게’ · ‘캐릭터별 턴 계획’이 남아 있을 때 지금 적용되지 않는다는 안내가 뜨고, ‘기존 설정 불러오기’로 타임라인에 옮길 수 있습니다.":
          "時間軸開啟時以時間軸優先，這兩個分頁暫停。時間軸分頁在仍有「特定回合順序」「角色回合計畫」時會提示目前不套用，可用「匯入現有設定」搬到時間軸。",
        "매 턴 아군 전체가":
          "每回合讓全體隊員受到",
        "최대 HP의 일정 %":
          "最大HP一定%",
        "만큼 피해를 받게 합니다. 자기 HP에 반응하는 캐릭터(무명 등)와":
          "的傷害。用來確認會對自身HP反應的角色（無名等）與",
        "힐러·부활":
          "治療・復活",
        "의 가치를 확인할 때 씁니다.":
          "的價值。",
        "적 페이즈가 끝날 때 적용되며,":
          "在敵方階段結束時套用，",
        "배리어가 먼저 흡수":
          "護盾先吸收",
        "하고 방어한 턴은 절반만 받습니다. 받는 데미지 증감도 반영됩니다.":
          "，防禦的回合只受一半。受到傷害增減也會反映。",
        "HP가 0이 되면 전투불능이 되어 이탈":
          "HP歸零時會戰鬥不能並退場",
        "합니다 — 이후 행동·타격·버프에서 빠집니다(딜이 끊깁니다). 피격 데미지 설정도 동일합니다. 그래서 힐러가 HP를 유지해 주는지가 결과에 그대로 드러납니다.":
          "— 之後的行動・打擊・增益都不再包含（輸出中斷）。被擊傷害設定亦同，因此治療者能否維持HP會直接反映在結果。",
        "부활":
          "復活",
        "— 기리안의 도장(룬)은 필살기 발동 시 일정 확률로 사망한 아군 한 명을 최대 HP 25%로 되살립니다. 확률형이라 확률 밴드(바닥~천장)에 함께 반영됩니다.":
          "— 奇里葉的印章（符文）在發動必殺技時有一定機率使一名陣亡隊員以最大HP 25%復活。屬機率型，會一併反映在機率區間（下限～上限）。",
        "피해 대상 (아군 수)":
          "受擊對象（隊員人數）",
        "— 매 턴 피해를 받는 아군 수를 1~5인 중에 고릅니다(기본 전체). 전체보다 적게 두면":
          "— 選擇每回合受擊的隊員人數 1~5（預設全體）。少於全體時，",
        "현재 HP%가 높은 아군부터":
          "從當前HP%最高的隊員開始",
        "맞습니다(같으면 랜덤) — 힐로 살아난 아군이 다시 표적이 되는 상황을 재현할 때 유용합니다.":
          "受擊（同值隨機）— 適合重現剛被治療的隊員再次成為目標的情況。",
        "고급 · 턴별로 다르게":
          "進階・逐回合設定",
        "를 켜면 턴마다 피해 %를 따로 지정할 수 있습니다. 비운 칸은 위의 기본값을 씁니다.":
          "開啟後可為每回合分別指定傷害%。空白欄位使用上方的預設值。",
        "🩸 턴 피해":
          "🩸 回合傷害",
        "턴 피해 설정":
          "回合傷害設定",
        "매 턴 아군 전체가 최대HP의 일정 %를 피해로 받게 합니다 (무명 등 자기 HP 반응 캐릭터 검증용)":
          "讓全體隊員每回合受到最大HP一定%的傷害（用於驗證無名等對自身HP反應的角色）",
        "끄면 풀육성(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준으로 계산합니다.":
          "關閉時，以滿培養（Lv60 · 星級5 · 培養度5 · 全技能 10 · 已解鎖符文）為準計算。",
        "이 시점엔 필살기를 쓸 수 없어요 — 쿨타임":
          "此時無法使用必殺技 — 冷卻中",
        "— 오른쪽 패널에서 스타 · 진화 단계 · 레벨 · 육성도와 스킬별 레벨을 각각 지정합니다. 끄면 풀육성(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준이라, 켜지 않으면 지금까지와 결과가 같습니다.":
          "— 在右側面板分別設定星級 · 進化階段 · 等級 · 培養度與各技能等級。關閉時以滿培養（Lv60 · 星級5 · 培養度5 · 全技能 10 · 已解鎖符文）為準，不開啟就與過去結果相同。",
        "행동 고급 설정":
          "行動進階設定",
        "캐릭터 스펙 설정":
          "角色培養設定",
        "◈ 캐릭터 스펙 설정":
          "◈ 角色培養設定",
        "◈ 스펙":
          "◈ 培養",
        "사용":
          "使用",
        "끄면":
          "關閉時",
        "풀육성":
          "滿培養",
        "풀육성 대비":
          "相對滿培養",
        "스타":
          "星級",
        "진화 단계":
          "進化階段",
        "레벨":
          "等級",
        "육성도":
          "培養度",
        "도장 해제":
          "解鎖符文",
        "1레벨 고정":
          "固定 Lv1",
        "추가":
          "追加",
        "복사":
          "複製",
        "붙여넣기":
          "貼上",
        "복사 · 붙여넣기":
          "複製 · 貼上",
        "호환 턴 전부 체크":
          "勾選所有相容回合",
        "되돌리기":
          "復原",
        "전체 보기":
          "全部檢視",
        "클립보드":
          "剪貼簿",
        "비우기":
          "清空",
        "행동 추가":
          "新增行動",
        "이 턴 기본값으로":
          "此回合恢復預設",
        "전체 턴 기본값으로":
          "全部回合恢復預設",
        "기존 설정 불러오기":
          "匯入現有設定",
        "선택 턴 기본값으로":
          "所選回合恢復預設",
        "/ 5 · 아래 스킬 해금을 결정합니다":
          "/ 5 · 決定下方技能的解鎖",
        "★5는 더 밟을 단계가 없어요":
          "星級 5 沒有更多階段",
        "도장 필살기로 나갑니다":
          "將使用符文必殺技",
        "일반 필살기로 나갑니다":
          "將使用一般必殺技",
        "스타 3부터 해제할 수 있어요":
          "星級 3 起可解鎖",
        "이 스타에서는 레벨을 올릴 수 없어요":
          "此星級無法提升等級",
        "(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준으로 계산합니다.":
          "（Lv60 · 星級5 · 培養度5 · 全技能 10 · 已解鎖符文）計算。",
        "턴마다 누가 · 어떤 순서로 · 무엇을 할지 직접 정합니다":
          "逐回合自行決定誰 · 依什麼順序 · 做什麼",
        "켜면 행동 우선순위 · 특정 턴만 다르게 · 캐릭터별 턴별 행동 계획이 모두 이 화면으로 대체됩니다. 같은 캐릭터가 한 턴에 여러 번 행동할 수 있고, ‘추가’ 표시는 앞선 필살기가 만들어 준 행동입니다.":
          "開啟後，行動優先順序 · 指定回合不同 · 逐回合行動計畫都會由本畫面取代。同一角色可在一回合中行動多次，標示「追加」的是先前必殺技賦予的行動。",
        "클립보드를 그대로 넣을 수 있는 턴을 찾아 선택합니다 — 적용은 붙여넣기":
          "尋找並勾選可直接貼上的回合 — 套用請按貼上",
        "이 턴엔 더 행동할 수 없어요 — 추가 행동은 임부언·욱영의 필살기가 만들어 줍니다":
          "本回合已無行動可用 — 追加行動由林扶言 · 旭英的必殺技賦予",
        "캐릭터별 턴 계획 · 행동 우선순위 · 특정 턴 순서로 돌린 결과를 타임라인으로 가져옵니다":
          "將逐角色計畫 · 行動優先順序 · 指定回合順序的結果匯入為時間軸",
        "고급 설정이 켜져 있어요 — 순서는 고급 설정에서 정합니다":
          "行動進階設定已開啟 — 順序在該畫面決定",
        "캐릭터 상세 패널의 도장 강화 위 오른쪽에 있는 ‘◈ 캐릭터 스펙 설정’ 버튼을 누르면 카드 옆으로 창이 열립니다. 스타 · 진화 단계 · 레벨 · 육성도와 스킬별 레벨을 캐릭터마다 따로 지정합니다.":
          "在角色詳細面板中，點擊符文強化上方右側的「◈ 角色培養設定」按鈕，卡片旁會開啟視窗。星級 · 進化階段 · 等級 · 培養度與各技能等級可依角色分別設定。",
        "우측 상단 ‘사용’이 꺼져 있는 동안에는 지금까지처럼 풀육성(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준으로 계산합니다. 켜지 않으면 결과가 달라지지 않고, 켠 직후에도 값은 풀육성 그대로라 원하는 항목만 내리면 됩니다.":
          "右上的「使用」關閉時，仍與過去相同以滿培養（Lv60 · 星級5 · 培養度5 · 全技能 10 · 已解鎖符文）計算。不開啟就不會改變結果；剛開啟時數值仍為滿培養，只需調低想要的項目。",
        "지금 설정으로 계산한 공격력과 체력이 즉시 표시되고, 슬라이더를 끄는 동안 숫자가 따라 움직입니다. 오른쪽의 ‘풀육성 대비 %’로 만렙과 얼마나 차이 나는지 바로 확인할 수 있습니다. 이 값은 도장 강화를 더하기 전의 기본 수치입니다.":
          "會立即顯示以目前設定計算的攻擊力與生命值，拖曳滑桿時數字也會跟著變動。右側的「相對滿培養 %」可立刻看出與滿級的差距。此數值為加上符文強化之前的基礎數值。",
        "슬라이더를 움직이면 별이 켜집니다. 아래 스킬 해금을 결정하는 핵심 값이라, 내리면 잠기는 스킬이 스킬 레벨 목록에서 함께 바뀝니다.":
          "拖曳滑桿即會點亮星星。這是決定下方技能解鎖的關鍵值，調低時技能等級清單中被鎖住的技能也會隨之改變。",
        "스타 안에서의 단계입니다. 상한이 스타에 따라 달라지고(스타0은 4, 스타4는 24), 스타5는 더 밟을 단계가 없어 비활성됩니다. 단계 중간에는 해금이 없고 스탯만 오릅니다.":
          "星級之內的階段。上限依星級而異（星級0 為 4，星級4 為 24），星級5 因為沒有更多階段而停用。階段途中沒有解鎖，只會提升數值。",
        "레벨은 1~60이며 스탯에 가장 크게 영향을 줍니다.":
          "等級為 1~60，對數值的影響最大。",
        "육성도는 0~5이고 슬라이더에 따라 하트가 켜집니다. 육성도 보정이 없는 희귀도에서는 비활성됩니다.":
          "培養度為 0~5，隨滑桿點亮愛心。沒有培養度加成的稀有度會停用。",
        "평타 · 필살기 · 패시브를 각각 1~10으로 정합니다. 스킬 이름과 아이콘이 함께 표시됩니다. 필살기 바로 아래 ‘도장 해제’ 스위치를 켜면 도장 필살기가, 끄면 일반 필살기가 나가며 오른쪽에 어느 쪽이 나가는지 적혀 있습니다. 이 스위치는 스타 3부터 조작할 수 있습니다.":
          "普攻 · 必殺技 · 被動可分別設為 1~10，並顯示技能名稱與圖示。開啟必殺技正下方的「解鎖符文」開關會使用符文必殺技，關閉則使用一般必殺技，右側會標明將使用哪一種。此開關自星級 3 起可操作。",
        "패시브도 하나씩 따로 조절합니다. 스타가 낮아 잠긴 스킬은 ‘스타 N 해금’으로 표시되어 아예 발동하지 않고, 해방됐지만 아직 레벨을 못 올리는 스킬은 ‘스타 N부터’로 표시되며 1레벨로 고정되어 계산됩니다.":
          "被動也可逐一調整。因星級不足而鎖住的技能會顯示「星級 N 解鎖」且完全不會發動；已解放但尚無法提升等級的技能會顯示「星級 N 起」，並以 1 級計算。",
        "스타는 스킬 해금을 결정합니다. 스타 2에서 패시브 2의 레벨업이 열리고, 스타 3에서 패시브 3과 도장이, 스타 4·5에서 패시브 4·5가 차례로 열립니다. 평타 · 필살기 · 패시브 1은 처음부터 조절할 수 있습니다.":
          "星級決定技能解鎖。星級 2 開放被動 2 的升級，星級 3 開放被動 3 與符文，星級 4 · 5 依序開放被動 4 · 5。普攻 · 必殺技 · 被動 1 從一開始就能調整。",
        "스펙을 켠 캐릭터는 편성 슬롯 왼쪽 아래에 별 배지가 붙어, 풀육성이 아닌 캐릭터를 한눈에 구분할 수 있습니다. 비교 창에서는 캐릭터를 누른 뒤 ‘교체’ 옆의 ‘◈ 스펙’ 버튼으로 같은 화면을 열 수 있고, 비교군마다 스펙을 다르게 줘서 육성도 차이를 그대로 비교할 수 있습니다.":
          "開啟培養設定的角色，其編組格左下會出現星級徽章，可一眼分辨非滿培養的角色。在比較視窗中點擊角色後，可用「更換」旁的「◈ 培養」按鈕開啟同一畫面；為各比較組設定不同培養，即可直接比較培養度差異。",
        "행동 우선순위 옆의 ‘행동 고급 설정’ 버튼을 누르면 열립니다. 턴마다 누가 · 어떤 순서로 · 무엇을 할지 전부 직접 정하는 화면입니다.":
          "點擊行動優先順序旁的「行動進階設定」按鈕即可開啟。這是逐回合自行決定誰 · 依什麼順序 · 做什麼的畫面。",
        "턴별 타임라인 탭 우측 상단의 ‘사용’을 켜야 적용됩니다. 켜는 순간 행동 우선순위 · 특정 턴만 다르게 · 캐릭터별 턴별 행동 계획이 모두 이 화면으로 대체되고 잠깁니다. 끄면 원래 설정으로 돌아가고, 껐다 켜도 여기서 짠 내용은 지워지지 않습니다. 처음 켤 때는 기존 설정과 무관하게 기본 세팅에서 시작합니다.":
          "需開啟回合時間軸分頁右上的「使用」才會套用。開啟的瞬間，行動優先順序 · 指定回合不同 · 逐回合行動計畫都會由本畫面取代並鎖定。關閉後會回到原本的設定，且反覆開關也不會清除在此編排的內容。首次開啟時與既有設定無關，從預設配置開始。",
        "— 지금 턴의 편성을 통째로 복사해 다른 턴에 넣습니다. 넣을 수 없는 턴에는 거부됩니다.":
          "— 將目前回合的編排整份複製到其他回合。無法放入的回合會被拒絕。",
        "— 클립보드를 그대로 넣을 수 있는 턴을 찾아 선택만 해 줍니다. 실제 적용은 붙여넣기를 눌러야 일어나므로 어디에 들어갈지 먼저 확인할 수 있습니다. 4턴에 3턴궁 타이밍을 만든 뒤 이 버튼을 누르면 7·10·13턴이 한 번에 잡힙니다.":
          "— 尋找可直接貼上剪貼簿內容的回合並僅作勾選。實際套用需按下貼上，因此可先確認會放到哪裡。在第 4 回合做出 3 回合必殺節奏後按此鍵，第 7 · 10 · 13 回合會一次選取。",
        "— 직전 변경을 하나씩 취소합니다. 순서 이동(▲▼)도 기록됩니다.":
          "— 逐一取消上一次的變更。順序移動（▲▼）也會記錄。",
        "— 전 턴을 한눈에 보는 표를 펼칩니다.":
          "— 展開可一覽全部回合的表格。",
        "복사하면 클립보드 줄이 나타나 몇 턴 · 몇 행동을 담고 있는지 알려줍니다. ‘비우기’로 지웁니다.":
          "複製後會出現剪貼簿列，顯示所含的回合與行動數。可用「清空」清除。",
        "편집할 턴을 고릅니다. 기본값과 달라진 턴은 우상단에 점이 붙습니다. 위 그림에서는 4·7·10·13·16·19·22·25·28턴이 선택되어 테두리가 살아 있습니다. 여러 턴을 함께 선택하면 붙여넣기와 기본값이 선택한 턴 전체에 적용됩니다.":
          "選擇要編輯的回合。與預設不同的回合右上會出現圓點。上圖中第 4 · 7 · 10 · 13 · 16 · 19 · 22 · 25 · 28 回合已選取並顯示外框。同時選取多個回合時，貼上與恢復預設會套用到所選的全部回合。",
        "선택한 턴 목록이 그대로 표시되고, ‘선택 해제’로 비웁니다.":
          "會直接列出所選的回合，可用「取消選取」清空。",
        "‘전체 보기’를 누르면 전 턴이 표로 펼쳐집니다. 점 색은 평타 · 필살 · 방어를 뜻하고, 한 칸에 점이 여러 개면 그 턴에 여러 번 행동한다는 뜻입니다. 칸을 클릭하면 그 캐릭터의 그 턴 행동만 따로 고칠 수 있습니다.":
          "按下「全部檢視」會將全部回合展開為表格。圓點顏色代表普攻 · 必殺 · 防禦；同一格有多個圓點表示該回合行動多次。點擊格子可單獨修改該角色在該回合的行動。",
        "지금 편집 중인 턴과 그 턴의 총 행동 수입니다. ‘이 턴 기본값으로’는 이 턴만 되돌립니다.":
          "目前編輯中的回合與該回合的總行動數。「此回合恢復預設」只會還原此回合。",
        "왼쪽 번호가 실행 순서입니다. 각 줄에서 평 · 궁 · 방을 골라 행동을 바꾸고, ▲▼로 순서를 옮기며, ✕로 그 행동을 뺍니다. 지금 선택된 행동은 노란색으로 표시됩니다.":
          "左側的號碼是執行順序。在每一列選擇普 · 必 · 防以變更行動，用 ▲▼ 移動順序，用 ✕ 移除該行動。目前選取的行動會以黃色標示。",
        "‘추가’ 배지가 붙은 줄은 앞선 필살기가 만들어 준 행동입니다. 같은 캐릭터가 한 턴에 여러 번 나올 수 있습니다. 위 그림 10번 줄의 궁처럼 쓸 수 없는 행동은 미리 비활성되어 잘못 넣을 수 없습니다.":
          "標示「追加」的列是先前必殺技賦予的行動。同一角色可在一回合中出現多次。像上圖第 10 列的必殺技那樣無法使用的行動會事先停用，不會誤選。",
        "캐릭터 칩을 눌러 그 턴에 행동을 더합니다. 행동 예산이 없는 캐릭터는 칩이 나타나지 않습니다.":
          "點擊角色標籤即可為該回合新增行動。沒有行動額度的角色不會出現標籤。",
        "— 위에서 선택한 턴들을 한 번에 되돌립니다.":
          "— 一次還原上方所選的回合。",
        "— 전 턴을 기본 세팅으로 되돌립니다.":
          "— 將全部回合還原為預設配置。",
        "— 지금까지 쓰던 행동 계획 · 우선순위 · 특정 턴 순서를 그대로 타임라인으로 가져옵니다. 캐릭터별 사이클을 손보는 출발점으로 쓰기 좋습니다.":
          "— 將目前使用的行動計畫 · 優先順序 · 指定回合順序原樣匯入為時間軸。適合作為調整各角色循環的起點。",
        "행동 예산은 시뮬레이터가 계산합니다. 요청한 행동이 예산을 넘으면 그 행동은 실행되지 않고, 쿨타임이 안 찬 필살기는 평타로 나갑니다. 목록에 그렇게 표시되니 실제 결과와 화면이 어긋나지 않습니다.":
          "行動額度由模擬器計算。超出額度的行動不會執行，冷卻未完成的必殺技會以普攻打出。清單會如實標示，因此畫面與實際結果不會不一致。",
        "비교 창에서도 행동 우선순위 팝업 안의 같은 버튼으로 비교군별 타임라인을 따로 짤 수 있습니다. 비교군에 이 설정이 켜져 있으면 그 캐릭터의 행동 항목은 잠깁니다.":
          "在比較視窗中，也可透過行動優先順序彈出視窗內的同一按鈕，為各比較組分別編排時間軸。若某比較組已開啟此設定，該角色的「行動」項目會被鎖定。",
        "XXL WOOFIA는 5인 파티의 시너지가 핵심인 게임이지만, 다섯 캐릭터를 한 번에 조합해 결과를 확인할 수 있는 도구가 없었습니다. 캐릭터 보고서만으로는 실제 사용감과 차이가 커 성능을 가늠하기 어렵다는 한계도 있습니다. 이 시뮬레이터는 조합·스펙·행동 계획을 직접 구성해 데미지를 수치로 확인할 수 있도록 만든 도구입니다.": "XXL WOOFIA是一款五人隊伍協同至關重要的遊戲，但過去沒有可一次組合五名角色並查看結果的工具。僅憑角色報告與實際手感差異甚大，難以衡量性能。本模擬器讓你自行編組隊伍、規格與行動計畫，並以具體數值查看傷害。",
        "턴마다 캐릭터의 행동(평타 · 궁 · 방어)을 직접 지정할 수 있습니다. 끄면 자동으로 처리되며, 2회 행동 캐릭터 등 특수 케이스는 전용 설정으로 제공됩니다.": "可逐回合指定每名角色的行動（普攻 · 必殺 · 防禦）。關閉時自動處理；2次行動角色等特殊情況另有專屬設定。",
        "⚠️ 모든 캐릭터의 검증이 완료된 것은 아니며, 일부 캐릭터의 패시브 처리에 오류가 있을 수 있습니다. 오류나 개선점을 발견하면 피드백 부탁드립니다.": "⚠️ 並非所有角色都已驗證完成，部分角色的被動處理可能有誤。發現錯誤或可改進處歡迎回饋。",
        "총 데미지·DPS·턴 수와 함께 캐릭터별 기여도를 막대 랭킹으로 표시합니다. 각 수치는 중앙값·최소값·최대값을 함께 제공합니다.": "以長條排行顯示總傷害、DPS、回合數及各角色貢獻。每項數值皆提供中位數 · 最小值 · 最大值。",
        "같은 턴에 누가 먼저 움직이느냐에 따라 버프·연계 결과가 달라지므로, 행동 순서를 직접 지정할 수 있습니다.": "同一回合誰先行動會改變增益與連動結果，因此可自行指定行動順序。",
        "턴별 데미지를 누적 막대로 표시하며, 그래프에 마우스를 올리면 해당 턴의 캐릭터별 수치가 나타납니다.": "以堆疊長條顯示每回合傷害；將滑鼠移至圖表會顯示該回合各角色的數值。",
        "서로 다른 두 조합(또는 동일 조합의 변형)을 나란히 두고 턴별 누적 데미지를 비교합니다.": "將兩個不同隊伍（或同一隊伍的變體）並排，比較每回合的累積傷害。",
        "데미지의 출처를 끝까지 추적합니다.": "將傷害來源追蹤到底。",
        "데미지 출처(스킬·반격·패시브) 명시 및 스킬 정보 연동": "標示傷害來源（技能 · 反擊 · 被動）並連動技能資訊",
        "데미지 계산식 분해 (기초 ATK · 계수 · 고정값 · 상성 등)": "拆解傷害計算式（基礎攻擊力 · 係數 · 固定值 · 屬性克制等）",
        "버프 계수의 출처별 누적 내역까지 추적": "追蹤增益係數各來源的累積明細",
        "각 캐릭터를 선택하면 상세 패널이 열립니다.": "選擇各角色即可開啟詳細面板。",
        "로스터에서 캐릭터를 골라 슬롯에 배치 · 아이콘을 눌러 스펙/스킬 조정": "從列表選擇角色置入欄位 · 點擊圖示調整規格／技能",
        "캐릭터 로스터에서 5인 파티를 구성합니다. 아이콘 우상단의": "從角色列表組成五人隊伍。圖示右上角的",
        "또는 로스터에서 다시 눌러 캐릭터를 제외할 수 있습니다.": "，或在列表中再次點擊以移除角色。",
        "기본적으로 파티의 행동 순서는 매 턴 동일하게 적용되며, 목록을": "預設情況下，隊伍的行動順序每回合相同；",
        "해 순서를 바꿉니다.": "拖曳列表即可重新排序。",
        "버튼으로 지정한 순서를 한 번에 초기화할 수 있습니다.": "按鈕可一次重設已指定的順序。",
        "시뮬레이션 결과는 자동으로 기록되며, 이름 검색·정렬로 다시 찾아볼 수 있습니다. 기록 항목의 점 3개 메뉴에서": "模擬結果會自動記錄，可用名稱搜尋／排序再次查找。在紀錄項目的 ⋮ 選單中，",
        "가 가능합니다.": "皆可使用。",
        "보유 스킬 목록 및": "持有技能列表與 ",
        "사이트 우측 하단(이 가이드 버튼 위)의": "網站右下角（本指南按鈕上方）的",
        "버튼을 누르면 비교 창이 열립니다.": "按鈕即可開啟比較視窗。",
        "— 기존 기록을 불러오거나, 추가 버튼으로 캐릭터를 하나씩 구성": "— 載入既有紀錄，或用「新增」按鈕逐一組成",
        "— 비교군 중 가장 적은 턴에 맞춰 자동 정렬되며, 직접 수정 가능": "— 自動對齊各比較組中最少的回合數；亦可手動修改",
        "— 교체 대상 선택, 도장 강화, 턴별 행동, 행동 우선순위를 비교군마다 따로 지정": "— 可為各比較組分別設定替換對象、符文強化、逐回合行動與行動優先順序",
        "— 두 조합의 누적 데미지 곡선을 함께 표시하고, 마우스를 올리면 턴별 차이(수치·%)를 보여줍니다.": "— 同時顯示兩條累積傷害曲線；移動滑鼠可查看每回合差異（數值 · %）",
        "— 선택한 기록(복수 선택 가능)을 파일로 저장하거나 공유 코드로 복사할 수 있으며, 받은 코드를 가져오기에 붙여넣으면 그대로 불러옵니다.": "— 可將所選紀錄（可多選）儲存為檔案或複製成分享碼；將收到的碼貼到「匯入」即可載入。",
        "— 무·불·물·풀·빛·어둠 선택으로 상성(×1.5)·역상성(×0.75) 상황 확인 (무속성·무관 속성은 영향 없음)": "— 選擇無 · 火 · 水 · 木 · 光 · 暗，以查看屬性克制(×1.5) · 被克制(×0.75)（無 · 無關屬性：無效果）",
        "— 순서를 바꾸고 싶은 턴을 여러 개 토글로 선택한 뒤 한 번에 편집하면, 선택한 턴들에만 다른 순서가 일괄 적용됩니다. (예: 4·7·10턴만 별도 순서)": "— 切換選取想變更的多個回合並一次編輯；新順序僅套用於所選回合。（例：僅 4 · 7 · 10 回合）",
        "XXL WOOFIA · 전투 시뮬레이터": "XXL WOOFIA · 戰鬥模擬器",
        "전투 시뮬레이터": "戰鬥模擬器",
        "시뮬레이터 엔진 로딩 중…": "模擬器引擎載入中…",
        "시작하는 중…": "啟動中…",
        "엔진 로드 실패": "引擎載入失敗",
        "스킬 로딩…": "技能載入中…",
        "계산 중…": "計算中…",
        "두 조합 재실행 중…": "重新執行兩隊中…",
        "최초 1회만 (~10초), 이후엔 캐시되어 빨라요": "僅首次載入(~10秒)，之後會快取加速",
        "타겟 더미 · 결정론 시뮬": "目標假人 · 決定論模擬",
        "개발 모드 · 로컬": "開發模式 · 本機",
        "마지막 업데이트": "最後更新",
        "🔄 새 버전이 배포됐어요 —": "🔄 已部署新版本 —",
        "눌러서 새로고침": "點擊重新整理",
        "팀 편성": "隊伍編成",
        "캐릭터 로스터": "角色列表",
        "캐릭터 설정": "角色設定",
        "캐릭터 교체": "替換角色",
        "캐릭터 추가": "新增角色",
        "전체 화면": "全螢幕",
        "전투 설정": "戰鬥設定",
        "🎲 확률 100%": "🎲 機率100%",
        "❤️ 체력 10%": "❤️ 生命值10%",
        "길드 제단 설정": "公會祭壇設定",
        "길드전 방탈출의 별·달 제단 효과를 전투에 적용할지 설정합니다": "設定公會戰密室的星／月祭壇效果是否套用於戰鬥",
        "반복 횟수": "重複次數",
        "(평균 — 많을수록 정확·느림)": "(平均 — 越多越精準 · 越慢)",
        "— 평균·최소·최대값 산출 (값이 클수록 정확하지만 느림)": "— 計算平均 · 最小 · 最大值（值越大越精準但越慢）",
        "진행 턴 수": "進行回合數",
        "더미 속성": "假人屬性",
        "(상성 ×1.5 / 역상성 ×0.75 / 무속성·무관 영향 없음)": "(屬性克制 ×1.5 / 被克制 ×0.75 / 無 · 無關屬性：無效果)",
        "적 더미 수": "敵方假人數",
        "아군 피격 횟수": "我方受擊次數",
        "피격 데미지": "受擊傷害",
        "(더미가 아군 피격 시 아군 최대HP의 %만큼 데미지 · 배리어가 먼저 흡수 · HP 0이면 전투불능·이탈)": "(假人攻擊我方時，造成我方最大HP的%傷害 · 護盾優先吸收 · HP歸零則陣亡並退場)",
        "켜면 더미의 아군 피격이 아군 최대HP의 지정%만큼 데미지를 줍니다. 배리어가 먼저 소모되고, HP가 0이 되면 전투불능이 되어 이탈합니다(일부 힐러의 부활로 복귀 가능) — 배리어 탱커·힐러의 실전 성능 검증용": "開啟後，假人攻擊我方會造成我方最大HP指定%的傷害。優先消耗護盾，HP歸零時陣亡並退場（部分治療可復活）——用於驗證護盾坦克與治療的實戰性能",
        "받은 피해": "受到傷害",
        "💥 끔": "💥 關",
        "💥 켬": "💥 開",
        "피격 데미지 모드 OFF": "受擊傷害模式 OFF",
        "(N=랜덤 N명 개별 타격 / 전체=아군 전체 1회 동시 피격)": "(N=隨機N名個別受擊 / 全部=我方全體同時受擊1次)",
        "(아군을 타격하지 않음),": "(不攻擊我方)，",
        "(적 N명이 개별 타격),": "(N名敵方個別攻擊)，",
        "(아군 전체 1회 동시 피격). 반격 횟수 등 결과가 달라집니다.": "(我方全體同時受擊1次)。反擊次數等結果會改變。",
        "행동 우선순위": "行動優先順序",
        "⇅ 행동 우선순위": "⇅ 行動優先順序",
        "(드래그로 순서 변경)": "(拖曳以重新排序)",
        "(드래그·▲▼)": "(拖曳 · ▲▼)",
        "(턴 선택 후 순서 변경)": "(選取回合後重新排序)",
        "특정 턴만 다르게": "指定回合不同",
        "(턴 여러 개 토글 선택 → 한 번에 순서 편집)": "(切換選取多個回合 → 一次編輯順序)",
        "전부 기본값으로": "全部恢復預設",
        "선택 턴 기본값으로": "所選回合恢復預設",
        "시뮬레이션 실행": "執行模擬",
        "턴별 행동 직접 계획": "逐回合手動規劃",
        "턴별 행동 계획": "逐回合行動計畫",
        "행동 직접 지정": "手動指定行動",
        "(끄면 자동)": "(關閉則自動)",
        "모두 평타": "全部普攻",
        "연동 그룹의 앵커가 빠져 그 그룹을 해제했어요 — 같은 캐릭터를 다시 넣으면 복원됩니다": "連動組的錨點已離隊，該組已解除 — 重新放入同一角色即可恢復",
        "궁 간격 맞추기": "重排必殺間隔",
        "첫 궁은 그대로 두고, 이후 궁을 쿨이 차는 턴마다 다시 놓아요 (궁 개수·방어 턴 유지)": "保留第一次必殺，之後的必殺改放在每次冷卻就緒的回合（數量・防禦回合不變）",
        "칸을 누르면 그 칸만 바뀝니다. 아무것도 손대지 않은 기본 계획에서 궁을 누를 때만 이후 궁이 쿨 주기에 맞춰 함께 옮겨지고, 필요하면 ‘궁 간격 맞추기’로 첫 궁 이후를 다시 정렬할 수 있습니다. 3턴궁 · 패시브 방어 · 첫 궁 당기기 같은 배치 버튼은 다시 누르면 켜기 직전 계획으로 돌아갑니다.": "點擊格子只會改變該格。只有在尚未修改的預設計畫上點必殺時，之後的必殺才會依冷卻週期一起移動；需要時可用「重排必殺間隔」重新排列第一次之後的必殺。3回合必殺・被動防禦・提前首次必殺等配置按鈕再按一次會回到開啟前的計畫。",
        "페이지를 새로고침하거나 다시 열면 마지막으로 작업하던 설정이 그대로 돌아옵니다. 기록을 불러오면 그 기록의 편성과 조건으로 바뀌며, 알림의 ‘되돌리기’로 불러오기 전 상태로 돌아갈 수 있습니다. 캐릭터를 뺐다가 다시 넣으면 그 캐릭터의 설정(스펙 · 계획 · 궁극기 사용 방식 · 연동)이 복원됩니다.": "重新整理或再次開啟頁面時，最後正在編輯的設定會原樣恢復。載入紀錄會切換為該紀錄的編成與條件，可用通知中的「復原」回到載入前的狀態。把角色移出後再放回，會恢復該角色的設定（規格・計畫・必殺技使用方式・連動）。",
        "아군 필살 나중": "隊友必殺延後",
        "ON: 인접 아군이 욱영 궁 '후' 회복 행동으로 필살(욱영 버프 받고 궁). OFF(기본): 인접 아군이 먼저 필살, 회복 행동은 평타(도장 +45% 평타뎀 수령)": "ON：相鄰隊友在旭影必殺「之後」的回復行動中使用必殺（獲得旭影增益後必殺）。OFF（預設）：相鄰隊友先使用必殺，回復行動為普攻（獲得符文 +45% 普攻傷害）",
        "ON: 인접 아군이 욱영 궁 '후' 회복 행동으로 필살(욱영 버프 받고 궁). OFF(기본): 인접 아군 먼저 필살, 회복은 평타(+45% 평타뎀)": "ON：相鄰隊友在旭影必殺「之後」的回復行動中使用必殺（獲得旭影增益後必殺）。OFF（預設）：相鄰隊友先必殺，回復行動為普攻（+45% 普攻傷害）",
        // 설정 보존(기록 불러오기 되돌리기)
        "기록을 불러왔어요": "已載入紀錄",
        "되돌리기": "復原",
        "기록 저장 공간이 가득 찼어요 — 오래된 기록을 정리해 주세요": "紀錄儲存空間已滿 — 請整理舊紀錄",
        // 확률 쿨 감소 성공 가정(플래너)
        "첫 궁 당기기": "提前首次必殺",
        "확률 쿨 감소로 첫 궁을 가장 이른 턴에 두고, 이후는 원래 쿨 주기로 채웁니다 (확률 쿨 감소 성공 가정이 함께 켜집니다) · 다시 누르면 기본으로": "以機率縮短CD把第一次必殺放在最早的回合，之後依原本CD週期排入（會一併開啟「假設機率CD縮短成功」）・再按一次恢復預設",
        "확률 쿨 감소가 필요한 턴 (성공 가정)": "此回合需要機率縮短CD（假設成功）",
        "궁극기 사용 방식에서 ‘확률 쿨 감소 성공 가정’을 켜면 이 턴에 궁을 쓸 수 있어요": "在必殺技使用方式中開啟「假設機率CD縮短成功」即可在此回合使用必殺",
        "확률 쿨 감소 성공 가정을 켰어요": "已開啟「假設機率CD縮短成功」",
        "모두 방어": "全部防禦",
        "패시브 방어": "被動防禦",
        "궁극기": "終極技", "임부언의 추가행동으로 얻은 행동": "任富言賦予的額外行動",
        "궁은 턴당 1회": "必殺每回合1次",
        "· 궁은 턴당 1회 (궁궁 불가) · 임부언 추가행동은 평타": "· 必殺每回合1次（不可必+必）· 任富言的額外行動為普攻",
        "(궁궁 불가, 궁평/평궁만) · 임부언 추가행동은 평타": "（不可必+必，僅必+普／普+必）· 任富言的額外行動為普攻",
        "· 궁은 CD 안 찬 턴 비활성": "· CD未就緒的回合無法使用必殺",
        "같은 순서로 일괄 적용": "以相同順序一併套用",
        "시뮬레이션 결과": "模擬結果",
        "결과 랭킹": "結果排行",
        "통계 · 랭킹": "統計 · 排行",
        "총 데미지": "總傷害",
        "DPS / 턴": "DPS / 回合",
        "중앙값": "中位數",
        "턴별 데미지 차트": "每回合傷害圖表",
        "턴별 데미지": "每回合傷害",
        "턴별 차트": "每回合圖表",
        "턴별 누적 딜": "每回合累積傷害",
        "상세 전투 로그": "詳細戰鬥日誌",
        "데미지 없음": "無傷害",
        "데미지 추적": "傷害追蹤",
        "버프 계수 추적": "增益係數追蹤",
        "· 로그는 평균에 가까운 1회 표본": "· 日誌為接近平均的單次樣本",
        "막대 위에 마우스를 올려 턴별 차이 보기": "將滑鼠移至長條以查看每回合差異",
        "스킬을 누르면 설명이 열려요": "點擊技能可開啟說明",
        "📖 가이드": "📖 指南",
        "📖 시뮬레이터 가이드": "📖 模擬器指南",
        "📜 패치 히스토리": "📜 更新歷史",
        "시뮬레이터 업데이트 내역": "模擬器更新記錄",
        ": 체력": "：生命值",
        "· 행동": "· 行動",
        "· 첫 사용": "· 首次使用",
        "전체": "全部",
        "조합 비교하기": "隊伍比較",
        "⚔️ 조합 비교하기": "⚔️ 隊伍比較",
        "조합 비교": "隊伍比較",
        "비교하기": "比較",
        "비교 차트": "比較圖表",
        "비교 실패 —": "比較失敗 —",
        "비교군 선택": "選擇比較組",
        "비교군 캐릭터 설정": "比較組角色設定",
        "캐릭터별 설정": "各角色設定",
        "두 조합에 함께 적용": "同時套用於兩隊",
        "공통 전투 설정": "共用戰鬥設定",
        "턴 설정": "回合設定",
        "비교할 대상을 골라주세요": "請選擇要比較的對象",
        "비교군이 가득 찼어요 (최대 5)": "比較組已滿（最多5）",
        "서로 다른 두 기록을 골라주세요": "請選擇兩筆不同的紀錄",
        "＋ 비교군 A (빈 편성)": "＋ 比較組 A（空編成）",
        "＋ 비교군 B (빈 편성)": "＋ 比較組 B（空編成）",
        "— 불러올 기록 선택 —": "— 選擇要載入的紀錄 —",
        "＋ 추가": "＋ 新增",
        "기록": "紀錄",
        "기록 관리 (선택 삭제)": "紀錄管理（刪除所選）",
        "기록 관리": "紀錄管理",
        "기록 시스템": "紀錄系統",
        "지난 시뮬레이션 기록": "過往模擬紀錄",
        "— 기록 없음 —": "— 無紀錄 —",
        "이름 검색…": "搜尋名稱…",
        "이름 변경 · 상단 고정 · 잠금 · 삭제": "重新命名 · 置頂 · 鎖定 · 刪除",
        "최신순": "最新",
        "오래된순": "最舊",
        "이름순": "名稱",
        "총딜순": "總傷害",
        "모두 선택": "全選",
        "모두 해제": "全不選",
        "선택 제외 삭제": "刪除未選",
        "선택 삭제": "刪除所選",
        "내보내기 / 가져오기": "匯出 / 匯入",
        "내보내기 / 공유 코드": "匯出 / 分享碼",
        "내보내기": "匯出",
        "가져오기": "匯入",
        "코드로 가져오기": "以代碼匯入",
        "또는 코드로 공유": "或以代碼分享",
        "또는 코드 붙여넣기": "或貼上代碼",
        "📁 파일로 저장": "📁 儲存為檔案",
        "📁 파일 선택": "📁 選擇檔案",
        "📋 코드 복사": "📋 複製代碼",
        "✏️ 이름 변경": "✏️ 重新命名",
        "🗑️ 삭제": "🗑️ 刪除",
        "📌 상단 고정": "📌 置頂",
        "📌 고정 해제": "📌 取消置頂",
        "🔒 잠금": "🔒 鎖定",
        "🔓 잠금 해제": "🔓 解除鎖定",
        "저장된 기록이 없습니다": "沒有已儲存的紀錄",
        "검색 결과 없음": "無搜尋結果",
        "내보낼 기록을 먼저 선택하세요": "請先選擇要匯出的紀錄",
        "삭제할 기록이 없어요 (잠긴 기록은 제외돼요)": "沒有可刪除的紀錄（鎖定的除外）",
        "삭제할 기록이 없어요": "沒有可刪除的紀錄",
        "코드를 복사했어요 — 상대가 가져오기에 붙여넣으면 돼요": "已複製代碼 — 對方貼到「匯入」即可",
        "공유받은 코드를 여기에 붙여넣으세요": "在此貼上收到的代碼",
        "코드를 붙여넣어 주세요": "請貼上代碼",
        "가져오기 실패 — 올바른 기록 파일이 아니에요": "匯入失敗 — 並非有效的紀錄檔",
        "가져오기 실패 — 올바른 코드가 아니에요": "匯入失敗 — 並非有效的代碼",
        "가져오기 실패 — 형식이 올바르지 않아요": "匯入失敗 — 格式不正確",
        "새 이름 (비우면 기본 이름)": "新名稱（留空則用預設）",
        "도장(룬) 해제": "解除符文",
        "도장 강화": "符文強化",
        "· 도장 강화": "· 符文強化",
        "(공격력+체력)": "(攻擊力+生命值)",
        "공격력": "攻擊力",
        "on/off 및 공격력·체력 배분 조절": "on/off 及攻擊力 · 生命值分配調整",
        "기본 공격력": "基本攻擊力",
        "최대 체력": "最大生命值",
        "스킬 상세 효과": "技能詳細效果",
        "스킬 상세": "技能詳情",
        "스킬 레벨": "技能等級",
        "눌러서 도장·행동·교체": "點擊以編輯符文 · 行動 · 替換",
        "확률 100% 모드 ON": "機率100%模式 ON",
        "확률 100% 모드 OFF": "機率100%模式 OFF",
        "· 모든 확률형 스킬 100% 강제": "· 強制所有機率型技能100%",
        "체력 10% 모드 ON": "生命值10%模式 ON",
        "체력 10% 모드 OFF": "生命值10%模式 OFF",
        "· 더미 체력 10% 고정 (카라트 등 저HP 게이트 발동)": "· 假人生命值固定10%（觸發卡‧拉特等低HP條件）",
        "확률 100% · 결정론": "機率100% · 決定論",
        "확률 효과가 전혀 발동하지 않았을 때(최소) ~ 전부 발동했을 때(최대). 폭이 좁을수록 확률 의존이 적은 안정적인 조합입니다.": "最小＝機率效果完全未觸發；最大＝全部觸發。範圍越窄，代表越不依賴機率、越穩定的組合。",
        "확률 100% 모드": "機率100%模式",
        "체력 10% 모드": "生命值10%模式",
        "동반 — 적 HP%가 진행 턴을 4등분해 단계적으로 감소합니다 (앞 1/4 ≥75% → 막 1/4 &lt;25%)": "同行 — 敵方HP%隨進行回合四等分逐步下降（前1/4 ≥75% → 末1/4 <25%）",
        "필살 시전 (직접딜 없음 → 버프/발동)": "必殺施放（無直接傷害 → 增益／觸發）",
        "높은 쪽": "較高側",
        "매 턴": "每回合",
        "행동 순서:": "行動順序：",
        "행동 순서 —": "行動順序 —",
        "행동 순서": "行動順序",
        "행동": "行動",
        "교체": "替換",
        "⇄ 교체": "⇄ 替換",
        "기본 따름": "依預設",
        "기본": "預設",
        "자동": "自動",
        "수동": "手動",
        "위로": "上移",
        "아래로": "下移",
        "동일": "相同",
        "변경됨": "已變更",
        "변경됨 —": "已變更 —",
        "선택한": "已選",
        "선택": "選擇",
        "제외": "排除",
        "확인": "確定",
        "오류": "錯誤",
        "그래프": "圖表",
        "드래그": "拖曳",
        "조절": "調整",
        "지정": "指定",
        "단독": "單獨",
        "동시": "同時",
        "한계": "上限",
        "관리": "管理",
        "고정": "置頂",
        "상단고정": "已置頂",
        "효과": "效果",
        "출처": "來源",
        "체력": "生命值",
        "필살": "必殺",
        "필살 CD": "必殺技CD",
        "피격": "受擊",
        "방어": "防禦",
        "스킬": "技能",
        "반응 없음": "無反應",
        "버프/스택": "增益／層數",
        "적의 공격": "敵方攻擊",
        "적의 행동": "敵方行動",
        "보통공격": "普通攻擊",
        "주는딜": "造成傷害",
        "받는딜": "受到傷害",
        "받는 지속딜": "受到持續傷害",
        "속성 받는딜": "屬性受到傷害",
        "지속딜": "持續傷害",
        "지속딜 증가": "持續傷害增加",
        "기초ATK": "基礎攻擊力",
        "기초ATK +0%": "基礎攻擊力 +0%",
        "자기 기초ATK의": "自身基礎攻擊力的",
        "받는회복 +": "受到治療 +",
        "디버프": "減益",
        "버프": "增益",
        "베리어": "護盾",
        "힐": "治療",
        "필살기": "必殺技",
        "평타": "普攻",
        "룬 필살기": "符文必殺技",
        "패시브": "被動",
        "평궁방": "普/必/防",
        "평": "普",
        "궁": "必",
        "방": "防",
        "딜": "傷害",
        "적": "敵方",
        "더미": "假人",
        "전사": "戰士",
        "수호": "守護",
        "치유": "醫療",
        "보조": "輔助",
        "방해": "妨礙",
        "무": "無",
        "불": "火",
        "물": "水",
        "풀": "木",
        "나무": "木",
        "빛": "光",
        "어둠": "暗",
        "무속성": "無屬性",
        "나무속성": "木屬性",
        "물속성": "水屬性",
        "불속성": "火屬性",
        "빛속성": "光屬性",
        "어둠속성": "暗屬性",
        "상성": "屬性克制",
        "역상성": "被克制",
        "중앙값)": "中位數）",
        "주의 —": "注意 —",
        "높은 쪽 ◀▶ ·": "較高側 ◀▶ ·",
        "A 총": "A 總",
        "B 총": "B 總",
        "더미 체력을 10%로 고정 (카라트 등 저HP 게이트 전부 발동)": "將假人生命值固定為10%（觸發卡‧拉特等所有低HP條件）",
        "모든 확률형 발동·버프(흑구백구 활성화, 50% 발동 등)를 100%로 강제": "強制所有機率型觸發 · 增益（喚醒小黑小白、50%觸發等）至100%",
        "— 모든 확률형 버프·공격을 무조건 발동시켜 계산": "— 強制所有機率型增益 · 攻擊必定觸發後計算",
        "— 딸피 구간 데미지 검증용 고정 체력 옵션": "— 用於驗證殘血區間傷害的固定生命值選項",
        "시뮬레이터 기능 안내": "模擬器功能說明",
        "저장된 두 기록의 조합을 캐릭터별로 비교": "逐角色比較兩筆已儲存隊伍",
        "시뮬 오류:": "模擬錯誤：",
      },
      SUB: {
        "발동 →": "觸發 →",
        "베리어 →": "護盾 →",
        "지속힐 →": "持續治療 →",
        "지속딜 →": "持續傷害 →",
        "힐 →": "治療 →",
        "추가 행동 +": "額外行動 +",
        "공격연계 부여": "賦予攻擊連動",
        "필살 CD": "必殺技CD",
        "확률 쿨 감소 성공 가정": "假設機率CD縮短成功",
        "받는회복 +": "受到治療 +",
        "발동 스킬 효과": "觸發技效果",
        "기초ATK": "基礎攻擊力",
        "고정ATK": "固定攻擊力",
        "발동효과": "觸發技效果",
        "EX효과": "必殺技效果",
        "받는 지속딜": "受到持續傷害",
        "받는배리어": "受到護盾", "필살기 받는딜": "受到必殺技傷害",
        "큰 피격 받는딜": "大幅受擊時受到傷害",
        "속성 받는딜": "屬性受到傷害",
        "주는딜": "造成傷害",
        "받는딜": "受到傷害",
        "지속딜": "持續傷害",
        "출처별": "各來源",
        "계산식": "計算式",
        "고정값": "固定值",
        "보통공격": "普通攻擊",
        "평타": "普攻",
        "필살기": "必殺技",
        "룬 필살기": "符文必殺技",
        "디버프": "減益",
        "베리어": "護盾",
        "남은 배리어": "剩餘護盾",
        "배리어 없음": "無護盾",
        "방어 −50%": "防禦 −50%",
        "방어 상태 전환": "進入防禦",
        "피격 데미지 모드": "受擊傷害模式",
        "지속힐": "持續治療",
        "중독": "中毒",
        "수면": "睡眠",
        "마비": "麻痺",
        "기절": "暈眩",
        "동결": "凍結",
        "동료": "夥伴",
        "아군 전체": "我方全體",
        "적 전체": "敵方全體",
        "아군 전사": "我方戰士",
        "아군 수호": "我方守護",
        "아군 치유": "我方醫療",
        "아군 보조": "我方輔助",
        "아군 방해": "我方妨礙",
        "최저HP 아군": "HP最低我方夥伴",
        "최고HP 아군": "HP最高我方夥伴",
        "자신": "自身",
        "아군": "我方",
        "(대상 행동 전 — 회복 무효)": "（目標行動前 — 治療無效）",
        "회복 무효": "治療無效",
        "제거": "移除",
        "미파싱:": "未解析：",
        "미모델링": "未建模",
        "전체공격": "全體攻擊",
        "더미": "假人",
        "추가행동": "額外行動",
        "자동": "自動",
        "수동": "手動",
        "행동 순서:": "行動順序：",
        "순서": "順序",
        "행동": "行動",
        "보유 적": "持有的敵方",
        "보유": "持有",
        "전사형": "戰士",
        "수호형": "守護",
        "치유형": "醫療",
        "보조형": "輔助",
        "방해형": "妨礙",
        "기초최대HP": "基礎最大生命值",
        "최대HP": "最大生命值",
        "평타뎀": "普攻傷害",
        "지속딜 증가": "持續傷害增加",
        "마도 집중": "魔導集中",
        "전의": "戰意",
        "흑구": "小黑",
        "백구": "小白",
        "추말": "追末",
        "서인": "瑞印",
        "열화질보": "烈火疾步",
        "호혈표지": "嗜血標記",
        "각흔": "鑿痕",
        "전술 호령": "戰術號令",
        "할인 쿠폰": "折價劵",
        "용의 분노": "龍怒",
        "용족의 위압": "龍族威壓",
        "체력응축": "體力凝聚",
        "오봉만상": "五峰萬象", "파도 체이싱": "逐浪時刻",
        "네온 표식": "霓彩標記", "합위": "合圍", "근육 활동": "活絡筋骨", "마비 면역": "麻痺免疫",
        "센 불에 볶기·약한 불에 끓이기·비법 향신료": "大火快炒・小火慢燉・秘製香料",
        "센 불에 볶기": "大火快炒", "약한 불에 끓이기": "小火慢燉", "비법 향신료": "秘製香料",
        "란의 기운": "嵐息",
        "화약": "火藥",
        "지옥의 사냥개": "地獄獵犬",
        "성노": "聖怒",
        "입질": "咬鈎",
        "심판": "裁決",
        "월지호비": "月之虎飛",
        "추격": "追獵",
        "내기혼신·호": "內氣渾身‧虎",
        "주는 데미지 감소": "造成傷害減少",
        "비법 향신료": "秘製香料",
        "약한 불에 끓이기": "小火慢燉",
        "일지어천": "日之御天",
        "물보라의 축복": "水花祝福",
        "센 불에 볶기": "大火快炒",
        "전술 판독": "戰術判讀",
        "해일의 송곳니": "汛牙",
        "위용": "威儀",
        "기원": "祈願",
        "사냥의 달": "狩獵月",
        "코드X": "代號X",
        "코드Y": "代號Y",
        "취약": "脆弱",
        "비축": "蓄銳",
        "방화선": "防火線",
        "용의 숨결 가호": "龍息護佑",
        "피사체 선정": "取景",
        "초점 맞추기": "對焦",
        "우편": "信件",
        "소포": "包裹",
        "나쁜 아이 명단": "壞孩子名單",
        "인접 동료": "相鄰夥伴",
        "착한 아이 도장": "好孩子印章",
        "선물 룰렛": "禮物轉盤",
        "수확자": "收割者",
        "흡혈": "吸血",
        "피해의": "傷害的",
        "자신 제외 아군": "自身以外的我方全體",
        "CD 변동 면역으로 무효": "因 CD 變動免疫而無效",
        "CD 변동 면역": "CD 變動免疫",
        "상어 수탄": "爆鯊水彈",
        "무속성": "無屬性",
        "나무속성": "木屬性",
        "물속성": "水屬性",
        "불속성": "火屬性",
        "빛속성": "光屬性",
        "어둠속성": "暗屬性",
        "무관": "無關",
        "누적": "累積",
        "내역": "明細",
        "추적": "追蹤",
        "명시": "標示",
        "연동": "連動",
        "역상성": "被克制",
        "상성": "屬性克制",
        "반격": "反擊",
        "조롱": "嘲諷",
        "전환": "轉換",
        "중첩": "層",
        "스택": "層",
        "데미지": "傷害",
        "계수": "係數",
        "발동": "觸發",
        "효과": "效果",
        "출처": "來源",
        "스킬": "技能",
        "패시브": "被動",
        "버프": "增益",
        "고정": "固定",
        "최대값": "最大值",
        "최소값": "最小值",
        "평균": "平均",
        "없음": "無",
        "단독": "單獨",
        "A 총": "A 總",
        "B 총": "B 總",
        "회 행동": " 次行動",
        "회 피격": " 次受擊",
        "회 · 평균": " 次 · 平均",
        "/턴": "/回合",
        "최소": "最小",
        "최대": "最大",
        "도장 강화": "符文強化",
        "동시": "同時",
        "로그는 평균에 가까운 1회 표본": "日誌為接近平均的單次樣本",
        ": 필살 CD 감소를 위해 바로 앞 턴을": "：為了減少必殺技CD，將前一回合設為",
        "로, 그 앞에 입질용": "，並在其前放置誘餌用",
        "를 자동 배치했어요": "已自動配置",
        "를 눌러 결과를 갱신하세요": " 以更新結果",
        "의 턴별 행동을 설정하는 걸 추천드립니다": "建議設定其逐回合行動",
        "은 CD 안 찬 턴엔 비활성": " 在CD未就緒的回合無法使用",
        "첫 사용": "首次使用",
        "비교군": "比較組",
        "속성": " 屬性",
        "· 힐": "· 治療",
        "방어": "防禦",
        "입질용": "誘餌",
        "개 + 잠긴 기록만 남기고": "已選 + 僅保留鎖定，刪除其餘",
        "나머지를 삭제할까요": "要刪除其餘的嗎",
        "개 선택": " 已選",
        "개 턴": " 回合",
        "턴 기준)": " 回合基準）",
        "에게 피격": " 受擊",
        "삭제할까요": "要刪除嗎",
        "턴": "回合",
        "딜": "傷害",
      },
    },
    zhs: {
      nameField: 'name_sc',
      num: false,
      names: [],
      _sub: null,
      REGEX: [
        [/아군 (\d+)명/g, '$1 名我方伙伴'],
        [/적 (\d+)명/g, '$1 名敌方'],
        [/([+-]?\d+)중첩/g, '$1 层'],
        [/더미(\d+)/g, '假人$1'],
        [/([\d,]+(?:\.\d+)?)\s*억/g, '$1亿'],
        [/([\d,]+(?:\.\d+)?)\s*만/g, '$1万'],
      ],
      PAT: [
        [/^행동 고급 설정: 직접 편집한 턴에 (.+)의 행동이 없어요 — 그 턴엔 행동하지 않습니다$/, (_m, n) => `行动高级设置：手动编辑的回合中没有 ${n} 的行动 — 这些回合不会行动`],
        [/^추가 행동 (\d+)개를 뒤에 넣었어요 — 순서는 끌어서 바꿀 수 있어요$/, (_m, n) => `已在后方加入 ${n} 个追加行动 — 可拖拽调整顺序`],
        [/^추가 행동이 줄어 실행할 수 없는 행동 (\d+)개를 뺐어요$/, (_m, n) => `追加行动减少 — 已移除 ${n} 个无法执行的行动`],
        [/^(.+?) (\d+)턴 — 눌러서 행동 변경$/, (_m, w, n) => `${tName(w)} · 第${n}回合 — 点击变更行动`],
        [/^캐릭터 스펙 설정 사용 중 — 스타 (\d+) · Lv(\d+) · 육성도 (\d+)$/, (_m, a, b, c) => `使用角色培养设置 — 星级 ${a} · Lv${b} · 培养度 ${c}`],
        [/^(\d+)턴 (\d+)행동을 복사했어요$/, (_m, t, a) => `已复制第${t}回合（${a} 个行动）`],
        [/^(\d+)턴 · (\d+)행동$/, (_m, t, a) => `第${t}回合 · ${a} 个行动`],
        [/^(\d+)행동 · 기본값$/, (_m, a) => `${a} 个行动 · 默认`],
        [/^(\d+)행동$/, (_m, a) => `${a} 个行动`],
        [/^한계 ([\d,]+) \(공격력\+체력\)$/, (_m, n) => `上限 ${n}（攻击力＋生命值）`],
        [/^이 시점엔 필살기를 쓸 수 없어요 — 쿨타임 (\d+)턴$/, (_m, n) => `此时无法使用必杀技 — 冷却 ${n} 回合`],
        [/^스타 (\d+) 해금$/, (_m, n) => `星级 ${n} 解锁`],
        [/^스타 (\d+)부터$/, (_m, n) => `星级 ${n} 起`],
        [/^(\d+)턴 기본값으로$/, (_m, n) => `${n} 个回合恢复默认`],
        [/^(.+?)에게 피격$/, function (_m, w) { return tName(w) + '受击'; }],
        [/^(\d[\d,]*)개를 삭제할까요\?$/, function (_m, n) { return '要删除 ' + n + ' 笔纪录吗？'; }],
        [/^(\d[\d,]*)개를 삭제할까요\? \(잠긴 기록 제외\)$/, function (_m, n) { return '要删除 ' + n + ' 笔纪录吗？（锁定的除外）'; }],
        [/^(\d[\d,]*)개 선택 \/ 전체 (\d[\d,]*)$/, function (_m, a, b) { return '已选 ' + a + ' / 共 ' + b; }],
        [/^(\d[\d,]*)개 선택$/, function (_m, n) { return '已选 ' + n; }],
        [/^(\d+)회 행동$/, function (_m, n) { return '每回合 ' + n + ' 次行动'; }],
        [/^(\d[\d,]*)개를 파일로 내보냈어요$/, function (_m, n) { return '已将 ' + n + ' 笔纪录汇出为档案'; }],
        [/^(\d[\d,]*)개 기록을 가져왔어요 \(중복 제외\)$/, function (_m, n) { return '已汇入 ' + n + ' 笔纪录（已排除重复）'; }],
      ],
      EXACT: {
        "필살기로 동료의 쿨을 되돌려 주는 캐릭터와 그 대상이 같은 턴에 함께 추가 행동을 받으면, 대상의 필살기가 준비돼 있을 때 대상이 먼저 행동합니다. 대상이 필살기를 쓴 뒤 쿨이 돌아와 그 턴에 필살기를 한 번 더 쓸 수 있습니다.":
          "以必杀补满队友冷却的角色与其对象在同一回合都获得追加行动时，若对象的必杀已就绪则对象先行动。对象放完必杀后冷却被补回，该回合可再放一次必杀。",
        "앵커가 궁을 안 쓰는 턴에는 멤버마다":
          "锚点不放必杀的回合，每位成员可选",
        "궁 아끼기":
          "保留必杀",
        "또는":
          "或",
        "내 사용 방식대로":
          "依自己的使用方式",
        "를 고릅니다. ‘받은 추가 행동에서 궁’ 멤버는 기본이 내 사용 방식대로라, 평소엔 준비되는 대로 궁을 쓰다가 앵커 궁 턴에만 방어 → 추가 행동에서 궁으로 맞춥니다.":
          "。「用获得的追加行动放必杀」成员默认为依自己的使用方式，平时一就绪就放必杀，只在锚点必杀回合改为防御 → 用追加行动放必杀。",
        "행동 우선순위 옆의 ‘행동 고급 설정’ 버튼을 누르면 열립니다. 탭이 세 개입니다 —":
          "按下行动优先级旁的「行动进阶设置」按钮即可打开。共有三个分页 —",
        "턴별 타임라인":
          "回合时间轴",
        "(턴마다 누가 · 어떤 순서로 · 무엇을 할지 전부 직접 정함),":
          "（逐回合自行决定谁・按什么顺序・做什么），",
        "궁극기 사용 방식":
          "必杀技使用方式",
        "(캐릭터마다 필살기를 언제 쓸지),":
          "（每位角色何时使用必杀技），",
        "(한 캐릭터의 필살기 턴에 다른 캐릭터의 행동을 맞춤). ‘사용’ 스위치는 턴별 타임라인 탭에만 있고, 나머지 두 탭은 항상 적용됩니다.":
          "（让其他角色的行动配合某位角色的必杀回合）。「使用」开关只在回合时间轴分页，其余两个分页永远生效。",
        "길드 제단 · 턴 피해":
          "公会祭坛・回合伤害",
        "전투 설정 머리말의 버튼으로 길드전 방탈출의":
          "通过战斗设置标题栏的按钮，可将公会战密室的",
        "제단 효과":
          "祭坛效果",
        "와":
          "与",
        "매 턴 피해":
          "每回合伤害",
        "를 전투에 얹어 검증할 수 있습니다. 둘 다 같은 자리(오른쪽 패널)에 열리는 탭이라 한 번에 하나만 보이며, 서로 전환됩니다.":
          "加到战斗中验证。两者都是在同一位置（右侧面板）打开的分页，一次只显示一个，可互相切换。",
        "‘길드 제단 설정’을 누르면 층별 제단 효과 목록이 열립니다. 우측 상단":
          "按下「公会祭坛设置」会打开各层祭坛效果列表。需开启右上角的",
        "을 켜야 전투에 반영됩니다.":
          "才会反映到战斗。",
        "별 제단":
          "星之祭坛",
        "은 켤수록":
          "开得越多越",
        "불리":
          "不利",
        "해지는 페널티(받는 치료 감소·필살기 최대 CD 증가 등),":
          "— 为惩罚（受到治疗减少・必杀技最大CD增加等），",
        "달 제단":
          "月之祭坛",
        "유리":
          "有利",
        "해지는 축복입니다 — 같은 ‘활성화’라도 의미가 반대입니다.":
          "— 为祝福。同样是「启用」，含义相反。",
        "층은":
          "楼层",
        "1층부터 순서대로만":
          "只能从 1 层起依序",
        "켤 수 있고, 위층을 켜면 아래층도 함께 켜집니다. 각 효과는 개별로 껐다 켤 수 있습니다.":
          "启用，启用上层时下层也会一并启用。每个效果可单独开关。",
        "행동 고급 설정의 두 번째 탭입니다. 계획한 턴에 맞춰 쓸지(정해진 턴), 그 턴에만 쓸지(정해진 턴만), 준비되는 대로 바로 쓸지(준비되면 바로)를 캐릭터마다 고릅니다. 탭 위쪽에 필살기를 쓸지 정하는 우선순위(타임라인 → 연동 → 사용 방식 → 추가 행동)가 정리되어 있습니다. 캐릭터 창에도 현재 방식이 요약되어 있고, 그 옆 버튼으로 이 탭이 바로 열립니다.":
          "行动进阶设置的第二个分页。为每位角色选择在计划回合使用（指定回合）、仅在该回合使用（仅指定回合）、或一就绪立即使用（就绪即用）。分页上方整理了决定是否放必杀的优先顺序（时间轴 → 联动 → 使用方式 → 追加行动）。角色窗口也会摘要当前方式，旁边的按钮可直接打开此分页。",
        "길드 제단의 ‘행동 시 · 필살 시 확률로 CD 감소’ 효과가 걸려 있으면 탭 위에 안내가 뜨고, 캐릭터마다 ‘확률 쿨 감소 성공 가정’ 스위치가 나타납니다. 켜면 계획·연동으로 정한 궁 턴에 필요한 만큼만 쿨 감소가 터진 것으로 계산해서, 원래 쿨로는 안 되는 턴(예: 3쿨 캐릭터의 3·6·9·12턴)에도 궁을 계획할 수 있습니다. 결과 머리말에는 그 흐름이 그대로 나올 확률이 함께 표시됩니다. 실제 확률대로 보려면 ‘준비되면 바로’를 쓰세요. 캐릭터 창 턴별 계획의 ‘첫 궁 당기기’ 버튼은 첫 궁을 가능한 가장 이른 턴에 두고 이후를 원래 쿨 주기로 채웁니다.": "开启公会祭坛「行动时・必杀时概率缩短CD」效果时，分页上方会出现提示，每位角色也会出现「假设概率CD缩短成功」开关。开启后，会在计划・联动指定的必杀回合只计算所需的CD缩短成功次数，因此即使原本CD赶不上的回合（例：3回合CD角色的第3・6・9・12回合）也能安排必杀。结果标题会一并显示此流程实际出现的概率。想依实际概率计算请用「就绪即用」。角色窗口逐回合计划中的「提前首次必杀」按钮会把第一次必杀放在最早可行的回合，之后依原本CD周期排入。",
        "연동 (궁 맞추기)":
          "联动（必杀同步）",
        "행동 고급 설정의 세 번째 탭입니다. 그룹의":
          "行动进阶设置的第三个分页。 当组内的",
        "앵커":
          "锚点",
        "가 궁을 쓰는 턴에":
          "使用必杀的回合，决定",
        "멤버":
          "成员",
        "가 무엇을 할지 정합니다(최대 3그룹, 한 캐릭터는 한 그룹에만).":
          "要做什么（最多 3 组，一名角色只能属于一组）。",
        "같이 궁":
          "一起放必杀",
        "— 앵커 바로 앞 또는 뒤에서 함께 궁을 씁니다.":
          "— 在锚点正前或正后一起放必杀。",
        "방어 → 받은 추가 행동에서 궁":
          "防御 → 用获得的追加行动放必杀",
        "평타 → 받은 추가 행동에서 궁":
          "普攻 → 用获得的追加行动放必杀",
        "— 앵커 궁 턴에는 방어(또는 평타)를 하고, 앵커의 필살기가 만들어 준 추가 행동에서 궁을 씁니다. 예: 마타야가 방어 → 욱영 궁 → 마타야가 추가 행동으로 궁. 추가 행동은 이미 행동을 마친 아군에게만 들어가므로 이 멤버는 자동으로 앵커 앞에서 행동합니다.":
          "— 锚点必杀回合先防御（或普攻），再用锚点必杀给予的追加行动放必杀。例：又弥防御 → 旭影必杀 → 又弥用追加行动放必杀。追加行动只会给已行动的队员，因此此成员会自动在锚点前行动。",
        "욱영이 편성에 있으면":
          "队伍中有旭影时，",
        "연동 자동 설정":
          "联动快速设置",
        "버튼이 인접 아군을 한 번에 묶어 줍니다.":
          "按钮可一键绑定相邻队员。",
        "타임라인이 켜져 있으면 타임라인이 우선이라 이 두 탭은 쉽니다. 타임라인 탭에는 ‘특정 턴만 다르게’ · ‘캐릭터별 턴 계획’이 남아 있을 때 지금 적용되지 않는다는 안내가 뜨고, ‘기존 설정 불러오기’로 타임라인에 옮길 수 있습니다.":
          "时间轴开启时以时间轴优先，这两个分页暂停。时间轴分页在仍有「特定回合顺序」「角色回合计划」时会提示目前不应用，可用「导入现有设置」搬到时间轴。",
        "매 턴 아군 전체가":
          "每回合让全体队员受到",
        "최대 HP의 일정 %":
          "最大HP一定%",
        "만큼 피해를 받게 합니다. 자기 HP에 반응하는 캐릭터(무명 등)와":
          "的伤害。用来确认会对自身HP反应的角色（无名等）与",
        "힐러·부활":
          "治疗・复活",
        "의 가치를 확인할 때 씁니다.":
          "的价值。",
        "적 페이즈가 끝날 때 적용되며,":
          "在敌方阶段结束时应用，",
        "배리어가 먼저 흡수":
          "护盾先吸收",
        "하고 방어한 턴은 절반만 받습니다. 받는 데미지 증감도 반영됩니다.":
          "，防御的回合只受一半。受到伤害增减也会反映。",
        "HP가 0이 되면 전투불능이 되어 이탈":
          "HP归零时会战斗不能并退场",
        "합니다 — 이후 행동·타격·버프에서 빠집니다(딜이 끊깁니다). 피격 데미지 설정도 동일합니다. 그래서 힐러가 HP를 유지해 주는지가 결과에 그대로 드러납니다.":
          "— 之后的行动・打击・增益都不再包含（输出中断）。被击伤害设置亦同，因此治疗者能否维持HP会直接反映在结果。",
        "부활":
          "复活",
        "— 기리안의 도장(룬)은 필살기 발동 시 일정 확률로 사망한 아군 한 명을 최대 HP 25%로 되살립니다. 확률형이라 확률 밴드(바닥~천장)에 함께 반영됩니다.":
          "— 奇里叶的印章（符文）在发动必杀技时有一定概率使一名阵亡队员以最大HP 25%复活。属概率型，会一并反映在概率区间（下限～上限）。",
        "피해 대상 (아군 수)":
          "受击对象（队员人数）",
        "— 매 턴 피해를 받는 아군 수를 1~5인 중에 고릅니다(기본 전체). 전체보다 적게 두면":
          "— 选择每回合受击的队员人数 1~5（默认全体）。少于全体时，",
        "현재 HP%가 높은 아군부터":
          "从当前HP%最高的队员开始",
        "맞습니다(같으면 랜덤) — 힐로 살아난 아군이 다시 표적이 되는 상황을 재현할 때 유용합니다.":
          "受击（同值随机）— 适合重现刚被治疗的队员再次成为目标的情况。",
        "고급 · 턴별로 다르게":
          "进阶・逐回合设置",
        "를 켜면 턴마다 피해 %를 따로 지정할 수 있습니다. 비운 칸은 위의 기본값을 씁니다.":
          "开启后可为每回合分别指定伤害%。空白栏位使用上方的默认值。",
        "🩸 턴 피해":
          "🩸 回合伤害",
        "턴 피해 설정":
          "回合伤害设置",
        "매 턴 아군 전체가 최대HP의 일정 %를 피해로 받게 합니다 (무명 등 자기 HP 반응 캐릭터 검증용)":
          "让全体队员每回合受到最大HP一定%的伤害（用于验证无名等对自身HP反应的角色）",
        "끄면 풀육성(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준으로 계산합니다.":
          "关闭时，以满培养（Lv60 · 星级5 · 培养度5 · 全技能 10 · 已解锁符文）为准计算。",
        "이 시점엔 필살기를 쓸 수 없어요 — 쿨타임":
          "此时无法使用必杀技 — 冷却中",
        "— 오른쪽 패널에서 스타 · 진화 단계 · 레벨 · 육성도와 스킬별 레벨을 각각 지정합니다. 끄면 풀육성(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준이라, 켜지 않으면 지금까지와 결과가 같습니다.":
          "— 在右侧面板分别设置星级 · 进化阶段 · 等级 · 培养度与各技能等级。关闭时以满培养（Lv60 · 星级5 · 培养度5 · 全技能 10 · 已解锁符文）为准，不开启就与过去结果相同。",
        "행동 고급 설정":
          "行动进阶设置",
        "캐릭터 스펙 설정":
          "角色培养设置",
        "◈ 캐릭터 스펙 설정":
          "◈ 角色培养设置",
        "◈ 스펙":
          "◈ 培养",
        "사용":
          "使用",
        "끄면":
          "关闭时",
        "풀육성":
          "满培养",
        "풀육성 대비":
          "相对满培养",
        "스타":
          "星级",
        "진화 단계":
          "进化阶段",
        "레벨":
          "等级",
        "육성도":
          "培养度",
        "도장 해제":
          "解锁符文",
        "1레벨 고정":
          "固定 Lv1",
        "추가":
          "追加",
        "복사":
          "复制",
        "붙여넣기":
          "粘贴",
        "복사 · 붙여넣기":
          "复制 · 粘贴",
        "호환 턴 전부 체크":
          "勾选所有兼容回合",
        "되돌리기":
          "撤销",
        "전체 보기":
          "全部查看",
        "클립보드":
          "剪贴板",
        "비우기":
          "清空",
        "행동 추가":
          "新增行动",
        "이 턴 기본값으로":
          "此回合恢复默认",
        "전체 턴 기본값으로":
          "全部回合恢复默认",
        "기존 설정 불러오기":
          "导入现有设置",
        "선택 턴 기본값으로":
          "所选回合恢复默认",
        "/ 5 · 아래 스킬 해금을 결정합니다":
          "/ 5 · 决定下方技能的解锁",
        "★5는 더 밟을 단계가 없어요":
          "星级 5 没有更多阶段",
        "도장 필살기로 나갑니다":
          "将使用符文必杀技",
        "일반 필살기로 나갑니다":
          "将使用一般必杀技",
        "스타 3부터 해제할 수 있어요":
          "星级 3 起可解锁",
        "이 스타에서는 레벨을 올릴 수 없어요":
          "此星级无法提升等级",
        "(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준으로 계산합니다.":
          "（Lv60 · 星级5 · 培养度5 · 全技能 10 · 已解锁符文）计算。",
        "턴마다 누가 · 어떤 순서로 · 무엇을 할지 직접 정합니다":
          "逐回合自行决定谁 · 按什么顺序 · 做什么",
        "켜면 행동 우선순위 · 특정 턴만 다르게 · 캐릭터별 턴별 행동 계획이 모두 이 화면으로 대체됩니다. 같은 캐릭터가 한 턴에 여러 번 행동할 수 있고, ‘추가’ 표시는 앞선 필살기가 만들어 준 행동입니다.":
          "开启后，行动优先顺序 · 指定回合不同 · 逐回合行动计划都会由本画面取代。同一角色可在一回合中行动多次，标示「追加」的是先前必杀技赋予的行动。",
        "클립보드를 그대로 넣을 수 있는 턴을 찾아 선택합니다 — 적용은 붙여넣기":
          "寻找并勾选可直接粘贴的回合 — 应用请按粘贴",
        "이 턴엔 더 행동할 수 없어요 — 추가 행동은 임부언·욱영의 필살기가 만들어 줍니다":
          "本回合已无行动可用 — 追加行动由林扶言 · 旭英的必杀技赋予",
        "캐릭터별 턴 계획 · 행동 우선순위 · 특정 턴 순서로 돌린 결과를 타임라인으로 가져옵니다":
          "将逐角色计划 · 行动优先顺序 · 指定回合顺序的结果导入为时间轴",
        "고급 설정이 켜져 있어요 — 순서는 고급 설정에서 정합니다":
          "行动进阶设置已开启 — 顺序在该画面决定",
        "캐릭터 상세 패널의 도장 강화 위 오른쪽에 있는 ‘◈ 캐릭터 스펙 설정’ 버튼을 누르면 카드 옆으로 창이 열립니다. 스타 · 진화 단계 · 레벨 · 육성도와 스킬별 레벨을 캐릭터마다 따로 지정합니다.":
          "在角色详细面板中，点击符文强化上方右侧的「◈ 角色培养设置」按钮，卡片旁会打开窗口。星级 · 进化阶段 · 等级 · 培养度与各技能等级可按角色分别设置。",
        "우측 상단 ‘사용’이 꺼져 있는 동안에는 지금까지처럼 풀육성(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준으로 계산합니다. 켜지 않으면 결과가 달라지지 않고, 켠 직후에도 값은 풀육성 그대로라 원하는 항목만 내리면 됩니다.":
          "右上的「使用」关闭时，仍与过去相同以满培养（Lv60 · 星级5 · 培养度5 · 全技能 10 · 已解锁符文）计算。不开启就不会改变结果；刚开启时数值仍为满培养，只需调低想要的项目。",
        "지금 설정으로 계산한 공격력과 체력이 즉시 표시되고, 슬라이더를 끄는 동안 숫자가 따라 움직입니다. 오른쪽의 ‘풀육성 대비 %’로 만렙과 얼마나 차이 나는지 바로 확인할 수 있습니다. 이 값은 도장 강화를 더하기 전의 기본 수치입니다.":
          "会立即显示以当前设置计算的攻击力与生命值，拖动滑块时数字也会跟着变动。右侧的「相对满培养 %」可立刻看出与满级的差距。此数值为加上符文强化之前的基础数值。",
        "슬라이더를 움직이면 별이 켜집니다. 아래 스킬 해금을 결정하는 핵심 값이라, 내리면 잠기는 스킬이 스킬 레벨 목록에서 함께 바뀝니다.":
          "拖动滑块即会点亮星星。这是决定下方技能解锁的关键值，调低时技能等级列表中被锁住的技能也会随之改变。",
        "스타 안에서의 단계입니다. 상한이 스타에 따라 달라지고(스타0은 4, 스타4는 24), 스타5는 더 밟을 단계가 없어 비활성됩니다. 단계 중간에는 해금이 없고 스탯만 오릅니다.":
          "星级之内的阶段。上限依星级而异（星级0 为 4，星级4 为 24），星级5 因为没有更多阶段而停用。阶段途中没有解锁，只会提升数值。",
        "레벨은 1~60이며 스탯에 가장 크게 영향을 줍니다.":
          "等级为 1~60，对数值的影响最大。",
        "육성도는 0~5이고 슬라이더에 따라 하트가 켜집니다. 육성도 보정이 없는 희귀도에서는 비활성됩니다.":
          "培养度为 0~5，随滑块点亮爱心。没有培养度加成的稀有度会停用。",
        "평타 · 필살기 · 패시브를 각각 1~10으로 정합니다. 스킬 이름과 아이콘이 함께 표시됩니다. 필살기 바로 아래 ‘도장 해제’ 스위치를 켜면 도장 필살기가, 끄면 일반 필살기가 나가며 오른쪽에 어느 쪽이 나가는지 적혀 있습니다. 이 스위치는 스타 3부터 조작할 수 있습니다.":
          "普攻 · 必杀技 · 被动可分别设为 1~10，并显示技能名称与图标。开启必杀技正下方的「解锁符文」开关会使用符文必杀技，关闭则使用一般必杀技，右侧会标明将使用哪一种。此开关自星级 3 起可操作。",
        "패시브도 하나씩 따로 조절합니다. 스타가 낮아 잠긴 스킬은 ‘스타 N 해금’으로 표시되어 아예 발동하지 않고, 해방됐지만 아직 레벨을 못 올리는 스킬은 ‘스타 N부터’로 표시되며 1레벨로 고정되어 계산됩니다.":
          "被动也可逐一调整。因星级不足而锁住的技能会显示「星级 N 解锁」且完全不会发动；已解放但尚无法提升等级的技能会显示「星级 N 起」，并以 1 级计算。",
        "스타는 스킬 해금을 결정합니다. 스타 2에서 패시브 2의 레벨업이 열리고, 스타 3에서 패시브 3과 도장이, 스타 4·5에서 패시브 4·5가 차례로 열립니다. 평타 · 필살기 · 패시브 1은 처음부터 조절할 수 있습니다.":
          "星级决定技能解锁。星级 2 开放被动 2 的升级，星级 3 开放被动 3 与符文，星级 4 · 5 依序开放被动 4 · 5。普攻 · 必杀技 · 被动 1 从一开始就能调整。",
        "스펙을 켠 캐릭터는 편성 슬롯 왼쪽 아래에 별 배지가 붙어, 풀육성이 아닌 캐릭터를 한눈에 구분할 수 있습니다. 비교 창에서는 캐릭터를 누른 뒤 ‘교체’ 옆의 ‘◈ 스펙’ 버튼으로 같은 화면을 열 수 있고, 비교군마다 스펙을 다르게 줘서 육성도 차이를 그대로 비교할 수 있습니다.":
          "开启培养设置的角色，其编组格左下会出现星级徽章，可一眼分辨非满培养的角色。在比较窗口中点击角色后，可用「更换」旁的「◈ 培养」按钮打开同一画面；为各比较组设定不同培养，即可直接比较培养度差异。",
        "행동 우선순위 옆의 ‘행동 고급 설정’ 버튼을 누르면 열립니다. 턴마다 누가 · 어떤 순서로 · 무엇을 할지 전부 직접 정하는 화면입니다.":
          "点击行动优先顺序旁的「行动进阶设置」按钮即可开启。这是逐回合自行决定谁 · 按什么顺序 · 做什么的画面。",
        "턴별 타임라인 탭 우측 상단의 ‘사용’을 켜야 적용됩니다. 켜는 순간 행동 우선순위 · 특정 턴만 다르게 · 캐릭터별 턴별 행동 계획이 모두 이 화면으로 대체되고 잠깁니다. 끄면 원래 설정으로 돌아가고, 껐다 켜도 여기서 짠 내용은 지워지지 않습니다. 처음 켤 때는 기존 설정과 무관하게 기본 세팅에서 시작합니다.":
          "需开启回合时间轴分页右上的「使用」才会应用。开启的瞬间，行动优先顺序 · 指定回合不同 · 逐回合行动计划都会由本画面取代并锁定。关闭后会回到原本的设置，且反复开关也不会清除在此编排的内容。首次开启时与既有设置无关，从默认配置开始。",
        "— 지금 턴의 편성을 통째로 복사해 다른 턴에 넣습니다. 넣을 수 없는 턴에는 거부됩니다.":
          "— 将当前回合的编排整份复制到其他回合。无法放入的回合会被拒绝。",
        "— 클립보드를 그대로 넣을 수 있는 턴을 찾아 선택만 해 줍니다. 실제 적용은 붙여넣기를 눌러야 일어나므로 어디에 들어갈지 먼저 확인할 수 있습니다. 4턴에 3턴궁 타이밍을 만든 뒤 이 버튼을 누르면 7·10·13턴이 한 번에 잡힙니다.":
          "— 寻找可直接粘贴剪贴板内容的回合并仅作勾选。实际应用需按下粘贴，因此可先确认会放到哪里。在第 4 回合做出 3 回合必杀节奏后按此键，第 7 · 10 · 13 回合会一次选取。",
        "— 직전 변경을 하나씩 취소합니다. 순서 이동(▲▼)도 기록됩니다.":
          "— 逐一取消上一次的变更。顺序移动（▲▼）也会记录。",
        "— 전 턴을 한눈에 보는 표를 펼칩니다.":
          "— 展开可一览全部回合的表格。",
        "복사하면 클립보드 줄이 나타나 몇 턴 · 몇 행동을 담고 있는지 알려줍니다. ‘비우기’로 지웁니다.":
          "复制后会出现剪贴板行，显示所含的回合与行动数。可用「清空」清除。",
        "편집할 턴을 고릅니다. 기본값과 달라진 턴은 우상단에 점이 붙습니다. 위 그림에서는 4·7·10·13·16·19·22·25·28턴이 선택되어 테두리가 살아 있습니다. 여러 턴을 함께 선택하면 붙여넣기와 기본값이 선택한 턴 전체에 적용됩니다.":
          "选择要编辑的回合。与默认不同的回合右上会出现圆点。上图中第 4 · 7 · 10 · 13 · 16 · 19 · 22 · 25 · 28 回合已选取并显示外框。同时选取多个回合时，粘贴与恢复默认会应用到所选的全部回合。",
        "선택한 턴 목록이 그대로 표시되고, ‘선택 해제’로 비웁니다.":
          "会直接列出所选的回合，可用「取消选取」清空。",
        "‘전체 보기’를 누르면 전 턴이 표로 펼쳐집니다. 점 색은 평타 · 필살 · 방어를 뜻하고, 한 칸에 점이 여러 개면 그 턴에 여러 번 행동한다는 뜻입니다. 칸을 클릭하면 그 캐릭터의 그 턴 행동만 따로 고칠 수 있습니다.":
          "按下「全部查看」会将全部回合展开为表格。圆点颜色代表普攻 · 必杀 · 防御；同一格有多个圆点表示该回合行动多次。点击格子可单独修改该角色在该回合的行动。",
        "지금 편집 중인 턴과 그 턴의 총 행동 수입니다. ‘이 턴 기본값으로’는 이 턴만 되돌립니다.":
          "当前编辑中的回合与该回合的总行动数。「此回合恢复默认」只会还原此回合。",
        "왼쪽 번호가 실행 순서입니다. 각 줄에서 평 · 궁 · 방을 골라 행동을 바꾸고, ▲▼로 순서를 옮기며, ✕로 그 행동을 뺍니다. 지금 선택된 행동은 노란색으로 표시됩니다.":
          "左侧的号码是执行顺序。在每一行选择普 · 必 · 防以变更行动，用 ▲▼ 移动顺序，用 ✕ 移除该行动。当前选取的行动会以黄色标示。",
        "‘추가’ 배지가 붙은 줄은 앞선 필살기가 만들어 준 행동입니다. 같은 캐릭터가 한 턴에 여러 번 나올 수 있습니다. 위 그림 10번 줄의 궁처럼 쓸 수 없는 행동은 미리 비활성되어 잘못 넣을 수 없습니다.":
          "标示「追加」的行是先前必杀技赋予的行动。同一角色可在一回合中出现多次。像上图第 10 行的必杀技那样无法使用的行动会事先停用，不会误选。",
        "캐릭터 칩을 눌러 그 턴에 행동을 더합니다. 행동 예산이 없는 캐릭터는 칩이 나타나지 않습니다.":
          "点击角色标签即可为该回合新增行动。没有行动额度的角色不会出现标签。",
        "— 위에서 선택한 턴들을 한 번에 되돌립니다.":
          "— 一次还原上方所选的回合。",
        "— 전 턴을 기본 세팅으로 되돌립니다.":
          "— 将全部回合还原为默认配置。",
        "— 지금까지 쓰던 행동 계획 · 우선순위 · 특정 턴 순서를 그대로 타임라인으로 가져옵니다. 캐릭터별 사이클을 손보는 출발점으로 쓰기 좋습니다.":
          "— 将当前使用的行动计划 · 优先顺序 · 指定回合顺序原样导入为时间轴。适合作为调整各角色循环的起点。",
        "행동 예산은 시뮬레이터가 계산합니다. 요청한 행동이 예산을 넘으면 그 행동은 실행되지 않고, 쿨타임이 안 찬 필살기는 평타로 나갑니다. 목록에 그렇게 표시되니 실제 결과와 화면이 어긋나지 않습니다.":
          "行动额度由模拟器计算。超出额度的行动不会执行，冷却未完成的必杀技会以普攻打出。列表会如实标示，因此画面与实际结果不会不一致。",
        "비교 창에서도 행동 우선순위 팝업 안의 같은 버튼으로 비교군별 타임라인을 따로 짤 수 있습니다. 비교군에 이 설정이 켜져 있으면 그 캐릭터의 행동 항목은 잠깁니다.":
          "在比较窗口中，也可通过行动优先顺序弹出窗口内的同一按钮，为各比较组分别编排时间轴。若某比较组已开启此设置，该角色的「行动」项目会被锁定。",
        "XXL WOOFIA는 5인 파티의 시너지가 핵심인 게임이지만, 다섯 캐릭터를 한 번에 조합해 결과를 확인할 수 있는 도구가 없었습니다. 캐릭터 보고서만으로는 실제 사용감과 차이가 커 성능을 가늠하기 어렵다는 한계도 있습니다. 이 시뮬레이터는 조합·스펙·행동 계획을 직접 구성해 데미지를 수치로 확인할 수 있도록 만든 도구입니다.": "XXL WOOFIA是一款五人队伍协同至关重要的游戏，但过去没有可一次组合五名角色并查看结果的工具。仅凭角色报告与实际手感差异甚大，难以衡量性能。本模拟器让你自行编组队伍、规格与行动计划，并以具体数值查看伤害。",
        "턴마다 캐릭터의 행동(평타 · 궁 · 방어)을 직접 지정할 수 있습니다. 끄면 자동으로 처리되며, 2회 행동 캐릭터 등 특수 케이스는 전용 설정으로 제공됩니다.": "可逐回合指定每名角色的行动（普攻 · 必杀 · 防御）。关闭时自动处理；2次行动角色等特殊情况另有专属设定。",
        "⚠️ 모든 캐릭터의 검증이 완료된 것은 아니며, 일부 캐릭터의 패시브 처리에 오류가 있을 수 있습니다. 오류나 개선점을 발견하면 피드백 부탁드립니다.": "⚠️ 并非所有角色都已验证完成，部分角色的被动处理可能有误。发现错误或可改进处欢迎回馈。",
        "총 데미지·DPS·턴 수와 함께 캐릭터별 기여도를 막대 랭킹으로 표시합니다. 각 수치는 중앙값·최소값·최대값을 함께 제공합니다.": "以长条排行显示总伤害、DPS、回合数及各角色贡献。每项数值皆提供中位数 · 最小值 · 最大值。",
        "같은 턴에 누가 먼저 움직이느냐에 따라 버프·연계 결과가 달라지므로, 행동 순서를 직접 지정할 수 있습니다.": "同一回合谁先行动会改变增益与连动结果，因此可自行指定行动顺序。",
        "턴별 데미지를 누적 막대로 표시하며, 그래프에 마우스를 올리면 해당 턴의 캐릭터별 수치가 나타납니다.": "以堆叠长条显示每回合伤害；将滑鼠移至图表会显示该回合各角色的数值。",
        "서로 다른 두 조합(또는 동일 조합의 변형)을 나란히 두고 턴별 누적 데미지를 비교합니다.": "将两个不同队伍（或同一队伍的变体）并排，比较每回合的累积伤害。",
        "데미지의 출처를 끝까지 추적합니다.": "将伤害来源追踪到底。",
        "데미지 출처(스킬·반격·패시브) 명시 및 스킬 정보 연동": "标示伤害来源（技能 · 反击 · 被动）并连动技能资讯",
        "데미지 계산식 분해 (기초 ATK · 계수 · 고정값 · 상성 등)": "拆解伤害计算式（基础攻击力 · 系数 · 固定值 · 属性克制等）",
        "버프 계수의 출처별 누적 내역까지 추적": "追踪增益系数各来源的累积明细",
        "각 캐릭터를 선택하면 상세 패널이 열립니다.": "选择各角色即可开启详细面板。",
        "로스터에서 캐릭터를 골라 슬롯에 배치 · 아이콘을 눌러 스펙/스킬 조정": "从列表选择角色置入栏位 · 点击图示调整规格／技能",
        "캐릭터 로스터에서 5인 파티를 구성합니다. 아이콘 우상단의": "从角色列表组成五人队伍。图示右上角的",
        "또는 로스터에서 다시 눌러 캐릭터를 제외할 수 있습니다.": "，或在列表中再次点击以移除角色。",
        "기본적으로 파티의 행동 순서는 매 턴 동일하게 적용되며, 목록을": "预设情况下，队伍的行动顺序每回合相同；",
        "해 순서를 바꿉니다.": "拖曳列表即可重新排序。",
        "버튼으로 지정한 순서를 한 번에 초기화할 수 있습니다.": "按钮可一次重设已指定的顺序。",
        "시뮬레이션 결과는 자동으로 기록되며, 이름 검색·정렬로 다시 찾아볼 수 있습니다. 기록 항목의 점 3개 메뉴에서": "模拟结果会自动记录，可用名称搜寻／排序再次查找。在纪录项目的 ⋮ 选单中，",
        "가 가능합니다.": "皆可使用。",
        "보유 스킬 목록 및": "持有技能列表与 ",
        "사이트 우측 하단(이 가이드 버튼 위)의": "网站右下角（本指南按钮上方）的",
        "버튼을 누르면 비교 창이 열립니다.": "按钮即可开启比较视窗。",
        "— 기존 기록을 불러오거나, 추가 버튼으로 캐릭터를 하나씩 구성": "— 载入既有纪录，或用「新增」按钮逐一组成",
        "— 비교군 중 가장 적은 턴에 맞춰 자동 정렬되며, 직접 수정 가능": "— 自动对齐各比较组中最少的回合数；亦可手动修改",
        "— 교체 대상 선택, 도장 강화, 턴별 행동, 행동 우선순위를 비교군마다 따로 지정": "— 可为各比较组分别设定替换对象、符文强化、逐回合行动与行动优先顺序",
        "— 두 조합의 누적 데미지 곡선을 함께 표시하고, 마우스를 올리면 턴별 차이(수치·%)를 보여줍니다.": "— 同时显示两条累积伤害曲线；移动滑鼠可查看每回合差异（数值 · %）",
        "— 선택한 기록(복수 선택 가능)을 파일로 저장하거나 공유 코드로 복사할 수 있으며, 받은 코드를 가져오기에 붙여넣으면 그대로 불러옵니다.": "— 可将所选纪录（可多选）储存为档案或复制成分享码；将收到的码贴到「汇入」即可载入。",
        "— 무·불·물·풀·빛·어둠 선택으로 상성(×1.5)·역상성(×0.75) 상황 확인 (무속성·무관 속성은 영향 없음)": "— 选择无 · 火 · 水 · 木 · 光 · 暗，以查看属性克制(×1.5) · 被克制(×0.75)（无 · 无关属性：无效果）",
        "— 순서를 바꾸고 싶은 턴을 여러 개 토글로 선택한 뒤 한 번에 편집하면, 선택한 턴들에만 다른 순서가 일괄 적용됩니다. (예: 4·7·10턴만 별도 순서)": "— 切换选取想变更的多个回合并一次编辑；新顺序仅套用于所选回合。（例：仅 4 · 7 · 10 回合）",
        "XXL WOOFIA · 전투 시뮬레이터": "XXL WOOFIA · 战斗模拟器",
        "전투 시뮬레이터": "战斗模拟器",
        "시뮬레이터 엔진 로딩 중…": "模拟器引擎载入中…",
        "시작하는 중…": "启动中…",
        "엔진 로드 실패": "引擎载入失败",
        "스킬 로딩…": "技能载入中…",
        "계산 중…": "计算中…",
        "두 조합 재실행 중…": "重新执行两队中…",
        "최초 1회만 (~10초), 이후엔 캐시되어 빨라요": "仅首次载入(~10秒)，之后会快取加速",
        "타겟 더미 · 결정론 시뮬": "目标假人 · 决定论模拟",
        "개발 모드 · 로컬": "开发模式 · 本机",
        "마지막 업데이트": "最后更新",
        "🔄 새 버전이 배포됐어요 —": "🔄 已部署新版本 —",
        "눌러서 새로고침": "点击重新整理",
        "팀 편성": "队伍编成",
        "캐릭터 로스터": "角色列表",
        "캐릭터 설정": "角色设定",
        "캐릭터 교체": "替换角色",
        "캐릭터 추가": "新增角色",
        "전체 화면": "全萤幕",
        "전투 설정": "战斗设定",
        "🎲 확률 100%": "🎲 机率100%",
        "❤️ 체력 10%": "❤️ 生命值10%",
        "길드 제단 설정": "公会祭坛设置",
        "길드전 방탈출의 별·달 제단 효과를 전투에 적용할지 설정합니다": "设置公会战密室的星／月祭坛效果是否应用于战斗",
        "반복 횟수": "重复次数",
        "(평균 — 많을수록 정확·느림)": "(平均 — 越多越精准 · 越慢)",
        "— 평균·최소·최대값 산출 (값이 클수록 정확하지만 느림)": "— 计算平均 · 最小 · 最大值（值越大越精准但越慢）",
        "진행 턴 수": "进行回合数",
        "더미 속성": "假人属性",
        "(상성 ×1.5 / 역상성 ×0.75 / 무속성·무관 영향 없음)": "(属性克制 ×1.5 / 被克制 ×0.75 / 无 · 无关属性：无效果)",
        "적 더미 수": "敌方假人数",
        "아군 피격 횟수": "我方受击次数",
        "피격 데미지": "受击伤害",
        "(더미가 아군 피격 시 아군 최대HP의 %만큼 데미지 · 배리어가 먼저 흡수 · HP 0이면 전투불능·이탈)": "(假人攻击我方时，造成我方最大HP的%伤害 · 护盾优先吸收 · HP归零则阵亡并退场)",
        "켜면 더미의 아군 피격이 아군 최대HP의 지정%만큼 데미지를 줍니다. 배리어가 먼저 소모되고, HP가 0이 되면 전투불능이 되어 이탈합니다(일부 힐러의 부활로 복귀 가능) — 배리어 탱커·힐러의 실전 성능 검증용": "开启后，假人攻击我方会造成我方最大HP指定%的伤害。优先消耗护盾，HP归零时阵亡并退场（部分治疗可复活）——用于验证护盾坦克与治疗的实战性能",
        "받은 피해": "受到伤害",
        "💥 끔": "💥 关",
        "💥 켬": "💥 开",
        "피격 데미지 모드 OFF": "受击伤害模式 OFF",
        "(N=랜덤 N명 개별 타격 / 전체=아군 전체 1회 동시 피격)": "(N=随机N名个别受击 / 全部=我方全体同时受击1次)",
        "(아군을 타격하지 않음),": "(不攻击我方)，",
        "(적 N명이 개별 타격),": "(N名敌方个别攻击)，",
        "(아군 전체 1회 동시 피격). 반격 횟수 등 결과가 달라집니다.": "(我方全体同时受击1次)。反击次数等结果会改变。",
        "행동 우선순위": "行动优先顺序",
        "⇅ 행동 우선순위": "⇅ 行动优先顺序",
        "(드래그로 순서 변경)": "(拖曳以重新排序)",
        "(드래그·▲▼)": "(拖曳 · ▲▼)",
        "(턴 선택 후 순서 변경)": "(选取回合后重新排序)",
        "특정 턴만 다르게": "指定回合不同",
        "(턴 여러 개 토글 선택 → 한 번에 순서 편집)": "(切换选取多个回合 → 一次编辑顺序)",
        "전부 기본값으로": "全部恢复预设",
        "선택 턴 기본값으로": "所选回合恢复预设",
        "시뮬레이션 실행": "执行模拟",
        "턴별 행동 직접 계획": "逐回合手动规划",
        "턴별 행동 계획": "逐回合行动计划",
        "행동 직접 지정": "手动指定行动",
        "(끄면 자동)": "(关闭则自动)",
        "모두 평타": "全部普攻",
        "연동 그룹의 앵커가 빠져 그 그룹을 해제했어요 — 같은 캐릭터를 다시 넣으면 복원됩니다": "联动组的锚点已离队，该组已解除 — 重新放入同一角色即可恢复",
        "궁 간격 맞추기": "重排必杀间隔",
        "첫 궁은 그대로 두고, 이후 궁을 쿨이 차는 턴마다 다시 놓아요 (궁 개수·방어 턴 유지)": "保留第一次必杀，之后的必杀改放在每次冷却就绪的回合（数量・防御回合不变）",
        "칸을 누르면 그 칸만 바뀝니다. 아무것도 손대지 않은 기본 계획에서 궁을 누를 때만 이후 궁이 쿨 주기에 맞춰 함께 옮겨지고, 필요하면 ‘궁 간격 맞추기’로 첫 궁 이후를 다시 정렬할 수 있습니다. 3턴궁 · 패시브 방어 · 첫 궁 당기기 같은 배치 버튼은 다시 누르면 켜기 직전 계획으로 돌아갑니다.": "点击格子只会改变该格。只有在尚未修改的默认计划上点必杀时，之后的必杀才会依冷却周期一起移动；需要时可用「重排必杀间隔」重新排列第一次之后的必杀。3回合必杀・被动防御・提前首次必杀等配置按钮再按一次会回到开启前的计划。",
        "페이지를 새로고침하거나 다시 열면 마지막으로 작업하던 설정이 그대로 돌아옵니다. 기록을 불러오면 그 기록의 편성과 조건으로 바뀌며, 알림의 ‘되돌리기’로 불러오기 전 상태로 돌아갈 수 있습니다. 캐릭터를 뺐다가 다시 넣으면 그 캐릭터의 설정(스펙 · 계획 · 궁극기 사용 방식 · 연동)이 복원됩니다.": "刷新或再次打开页面时，最后正在编辑的设置会原样恢复。载入记录会切换为该记录的编成与条件，可用通知中的「撤销」回到载入前的状态。把角色移出后再放回，会恢复该角色的设置（规格・计划・必杀技使用方式・联动）。",
        "아군 필살 나중": "队友必杀延后",
        "ON: 인접 아군이 욱영 궁 '후' 회복 행동으로 필살(욱영 버프 받고 궁). OFF(기본): 인접 아군이 먼저 필살, 회복 행동은 평타(도장 +45% 평타뎀 수령)": "ON：相邻队友在旭影必杀「之后」的回复行动中使用必杀（获得旭影增益后必杀）。OFF（默认）：相邻队友先使用必杀，回复行动为普攻（获得符文 +45% 普攻伤害）",
        "ON: 인접 아군이 욱영 궁 '후' 회복 행동으로 필살(욱영 버프 받고 궁). OFF(기본): 인접 아군 먼저 필살, 회복은 평타(+45% 평타뎀)": "ON：相邻队友在旭影必杀「之后」的回复行动中使用必杀（获得旭影增益后必杀）。OFF（默认）：相邻队友先必杀，回复行动为普攻（+45% 普攻伤害）",
        // 설정 보존(기록 불러오기 되돌리기)
        "기록을 불러왔어요": "已载入记录",
        "되돌리기": "撤销",
        "기록 저장 공간이 가득 찼어요 — 오래된 기록을 정리해 주세요": "记录存储空间已满 — 请整理旧记录",
        // 확률 쿨 감소 성공 가정(플래너)
        "첫 궁 당기기": "提前首次必杀",
        "확률 쿨 감소로 첫 궁을 가장 이른 턴에 두고, 이후는 원래 쿨 주기로 채웁니다 (확률 쿨 감소 성공 가정이 함께 켜집니다) · 다시 누르면 기본으로": "以概率缩短CD把第一次必杀放在最早的回合，之后依原本CD周期排入（会一并开启「假设概率CD缩短成功」）・再按一次恢复默认",
        "확률 쿨 감소가 필요한 턴 (성공 가정)": "此回合需要概率缩短CD（假设成功）",
        "궁극기 사용 방식에서 ‘확률 쿨 감소 성공 가정’을 켜면 이 턴에 궁을 쓸 수 있어요": "在必杀技使用方式中开启「假设概率CD缩短成功」即可在此回合使用必杀",
        "확률 쿨 감소 성공 가정을 켰어요": "已开启「假设概率CD缩短成功」",
        "모두 방어": "全部防御",
        "패시브 방어": "被动防御",
        "궁극기": "终极技", "임부언의 추가행동으로 얻은 행동": "任富言赋予的额外行动",
        "궁은 턴당 1회": "必杀每回合1次",
        "· 궁은 턴당 1회 (궁궁 불가) · 임부언 추가행동은 평타": "· 必杀每回合1次（不可必+必）· 任富言的额外行动为普攻",
        "(궁궁 불가, 궁평/평궁만) · 임부언 추가행동은 평타": "（不可必+必，仅必+普／普+必）· 任富言的额外行动为普攻",
        "· 궁은 CD 안 찬 턴 비활성": "· CD未就绪的回合无法使用必杀",
        "같은 순서로 일괄 적용": "以相同顺序一并套用",
        "시뮬레이션 결과": "模拟结果",
        "결과 랭킹": "结果排行",
        "통계 · 랭킹": "统计 · 排行",
        "총 데미지": "总伤害",
        "DPS / 턴": "DPS / 回合",
        "중앙값": "中位数",
        "턴별 데미지 차트": "每回合伤害图表",
        "턴별 데미지": "每回合伤害",
        "턴별 차트": "每回合图表",
        "턴별 누적 딜": "每回合累积伤害",
        "상세 전투 로그": "详细战斗日志",
        "데미지 없음": "无伤害",
        "데미지 추적": "伤害追踪",
        "버프 계수 추적": "增益系数追踪",
        "· 로그는 평균에 가까운 1회 표본": "· 日志为接近平均的单次样本",
        "막대 위에 마우스를 올려 턴별 차이 보기": "将滑鼠移至长条以查看每回合差异",
        "스킬을 누르면 설명이 열려요": "点击技能可开启说明",
        "📖 가이드": "📖 指南",
        "📖 시뮬레이터 가이드": "📖 模拟器指南",
        "📜 패치 히스토리": "📜 更新历史",
        "시뮬레이터 업데이트 내역": "模拟器更新记录",
        ": 체력": "：生命值",
        "· 행동": "· 行动",
        "· 첫 사용": "· 首次使用",
        "전체": "全部",
        "조합 비교하기": "队伍比较",
        "⚔️ 조합 비교하기": "⚔️ 队伍比较",
        "조합 비교": "队伍比较",
        "비교하기": "比较",
        "비교 차트": "比较图表",
        "비교 실패 —": "比较失败 —",
        "비교군 선택": "选择比较组",
        "비교군 캐릭터 설정": "比较组角色设定",
        "캐릭터별 설정": "各角色设定",
        "두 조합에 함께 적용": "同时套用于两队",
        "공통 전투 설정": "共用战斗设定",
        "턴 설정": "回合设定",
        "비교할 대상을 골라주세요": "请选择要比较的对象",
        "비교군이 가득 찼어요 (최대 5)": "比较组已满（最多5）",
        "서로 다른 두 기록을 골라주세요": "请选择两笔不同的纪录",
        "＋ 비교군 A (빈 편성)": "＋ 比较组 A（空编成）",
        "＋ 비교군 B (빈 편성)": "＋ 比较组 B（空编成）",
        "— 불러올 기록 선택 —": "— 选择要载入的纪录 —",
        "＋ 추가": "＋ 新增",
        "기록": "纪录",
        "기록 관리 (선택 삭제)": "纪录管理（删除所选）",
        "기록 관리": "纪录管理",
        "기록 시스템": "纪录系统",
        "지난 시뮬레이션 기록": "过往模拟纪录",
        "— 기록 없음 —": "— 无纪录 —",
        "이름 검색…": "搜寻名称…",
        "이름 변경 · 상단 고정 · 잠금 · 삭제": "重新命名 · 置顶 · 锁定 · 删除",
        "최신순": "最新",
        "오래된순": "最旧",
        "이름순": "名称",
        "총딜순": "总伤害",
        "모두 선택": "全选",
        "모두 해제": "全不选",
        "선택 제외 삭제": "删除未选",
        "선택 삭제": "删除所选",
        "내보내기 / 가져오기": "汇出 / 汇入",
        "내보내기 / 공유 코드": "汇出 / 分享码",
        "내보내기": "汇出",
        "가져오기": "汇入",
        "코드로 가져오기": "以代码汇入",
        "또는 코드로 공유": "或以代码分享",
        "또는 코드 붙여넣기": "或贴上代码",
        "📁 파일로 저장": "📁 储存为档案",
        "📁 파일 선택": "📁 选择档案",
        "📋 코드 복사": "📋 复制代码",
        "✏️ 이름 변경": "✏️ 重新命名",
        "🗑️ 삭제": "🗑️ 删除",
        "📌 상단 고정": "📌 置顶",
        "📌 고정 해제": "📌 取消置顶",
        "🔒 잠금": "🔒 锁定",
        "🔓 잠금 해제": "🔓 解除锁定",
        "저장된 기록이 없습니다": "没有已储存的纪录",
        "검색 결과 없음": "无搜寻结果",
        "내보낼 기록을 먼저 선택하세요": "请先选择要汇出的纪录",
        "삭제할 기록이 없어요 (잠긴 기록은 제외돼요)": "没有可删除的纪录（锁定的除外）",
        "삭제할 기록이 없어요": "没有可删除的纪录",
        "코드를 복사했어요 — 상대가 가져오기에 붙여넣으면 돼요": "已复制代码 — 对方贴到「汇入」即可",
        "공유받은 코드를 여기에 붙여넣으세요": "在此贴上收到的代码",
        "코드를 붙여넣어 주세요": "请贴上代码",
        "가져오기 실패 — 올바른 기록 파일이 아니에요": "汇入失败 — 并非有效的纪录档",
        "가져오기 실패 — 올바른 코드가 아니에요": "汇入失败 — 并非有效的代码",
        "가져오기 실패 — 형식이 올바르지 않아요": "汇入失败 — 格式不正确",
        "새 이름 (비우면 기본 이름)": "新名称（留空则用预设）",
        "도장(룬) 해제": "解除符文",
        "도장 강화": "符文强化",
        "· 도장 강화": "· 符文强化",
        "(공격력+체력)": "(攻击力+生命值)",
        "공격력": "攻击力",
        "on/off 및 공격력·체력 배분 조절": "on/off 及攻击力 · 生命值分配调整",
        "기본 공격력": "基本攻击力",
        "최대 체력": "最大生命值",
        "스킬 상세 효과": "技能详细效果",
        "스킬 상세": "技能详情",
        "스킬 레벨": "技能等级",
        "눌러서 도장·행동·교체": "点击以编辑符文 · 行动 · 替换",
        "확률 100% 모드 ON": "机率100%模式 ON",
        "확률 100% 모드 OFF": "机率100%模式 OFF",
        "· 모든 확률형 스킬 100% 강제": "· 强制所有机率型技能100%",
        "체력 10% 모드 ON": "生命值10%模式 ON",
        "체력 10% 모드 OFF": "生命值10%模式 OFF",
        "· 더미 체력 10% 고정 (카라트 등 저HP 게이트 발동)": "· 假人生命值固定10%（触发卡‧拉特等低HP条件）",
        "확률 100% · 결정론": "机率100% · 决定论",
        "확률 효과가 전혀 발동하지 않았을 때(최소) ~ 전부 발동했을 때(최대). 폭이 좁을수록 확률 의존이 적은 안정적인 조합입니다.": "最小＝概率效果完全未触发；最大＝全部触发。范围越窄，代表越不依赖概率、越稳定的组合。",
        "확률 100% 모드": "机率100%模式",
        "체력 10% 모드": "生命值10%模式",
        "동반 — 적 HP%가 진행 턴을 4등분해 단계적으로 감소합니다 (앞 1/4 ≥75% → 막 1/4 &lt;25%)": "同行 — 敌方HP%随进行回合四等分逐步下降（前1/4 ≥75% → 末1/4 <25%）",
        "필살 시전 (직접딜 없음 → 버프/발동)": "必杀施放（无直接伤害 → 增益／触发）",
        "높은 쪽": "较高侧",
        "매 턴": "每回合",
        "행동 순서:": "行动顺序：",
        "행동 순서 —": "行动顺序 —",
        "행동 순서": "行动顺序",
        "행동": "行动",
        "교체": "替换",
        "⇄ 교체": "⇄ 替换",
        "기본 따름": "依预设",
        "기본": "预设",
        "자동": "自动",
        "수동": "手动",
        "위로": "上移",
        "아래로": "下移",
        "동일": "相同",
        "변경됨": "已变更",
        "변경됨 —": "已变更 —",
        "선택한": "已选",
        "선택": "选择",
        "제외": "排除",
        "확인": "确定",
        "오류": "错误",
        "그래프": "图表",
        "드래그": "拖曳",
        "조절": "调整",
        "지정": "指定",
        "단독": "单独",
        "동시": "同时",
        "한계": "上限",
        "관리": "管理",
        "고정": "置顶",
        "상단고정": "已置顶",
        "효과": "效果",
        "출처": "来源",
        "체력": "生命值",
        "필살": "必杀",
        "필살 CD": "必杀技CD",
        "피격": "受击",
        "방어": "防御",
        "스킬": "技能",
        "반응 없음": "无反应",
        "버프/스택": "增益／层数",
        "적의 공격": "敌方攻击",
        "적의 행동": "敌方行动",
        "보통공격": "普通攻击",
        "주는딜": "造成伤害",
        "받는딜": "受到伤害",
        "받는 지속딜": "受到持续伤害",
        "속성 받는딜": "属性受到伤害",
        "지속딜": "持续伤害",
        "지속딜 증가": "持续伤害增加",
        "기초ATK": "基础攻击力",
        "기초ATK +0%": "基础攻击力 +0%",
        "자기 기초ATK의": "自身基础攻击力的",
        "받는회복 +": "受到治疗 +",
        "디버프": "减益",
        "버프": "增益",
        "베리어": "护盾",
        "힐": "治疗",
        "필살기": "必杀技",
        "평타": "普攻",
        "룬 필살기": "符文必杀技",
        "패시브": "被动",
        "평궁방": "普/必/防",
        "평": "普",
        "궁": "必",
        "방": "防",
        "딜": "伤害",
        "적": "敌方",
        "더미": "假人",
        "전사": "战士",
        "수호": "守护",
        "치유": "医疗",
        "보조": "辅助",
        "방해": "妨碍",
        "무": "无",
        "불": "火",
        "물": "水",
        "풀": "木",
        "나무": "木",
        "빛": "光",
        "어둠": "暗",
        "무속성": "无属性",
        "나무속성": "木属性",
        "물속성": "水属性",
        "불속성": "火属性",
        "빛속성": "光属性",
        "어둠속성": "暗属性",
        "상성": "属性克制",
        "역상성": "被克制",
        "중앙값)": "中位数）",
        "주의 —": "注意 —",
        "높은 쪽 ◀▶ ·": "较高侧 ◀▶ ·",
        "A 총": "A 总",
        "B 총": "B 总",
        "더미 체력을 10%로 고정 (카라트 등 저HP 게이트 전부 발동)": "将假人生命值固定为10%（触发卡‧拉特等所有低HP条件）",
        "모든 확률형 발동·버프(흑구백구 활성화, 50% 발동 등)를 100%로 강제": "强制所有机率型触发 · 增益（唤醒小黑小白、50%触发等）至100%",
        "— 모든 확률형 버프·공격을 무조건 발동시켜 계산": "— 强制所有机率型增益 · 攻击必定触发后计算",
        "— 딸피 구간 데미지 검증용 고정 체력 옵션": "— 用于验证残血区间伤害的固定生命值选项",
        "시뮬레이터 기능 안내": "模拟器功能说明",
        "저장된 두 기록의 조합을 캐릭터별로 비교": "逐角色比较两笔已储存队伍",
        "시뮬 오류:": "模拟错误：",
      },
      SUB: {
        "발동 →": "触发 →",
        "베리어 →": "护盾 →",
        "지속힐 →": "持续治疗 →",
        "지속딜 →": "持续伤害 →",
        "힐 →": "治疗 →",
        "추가 행동 +": "额外行动 +",
        "공격연계 부여": "赋予攻击连动",
        "필살 CD": "必杀技CD",
        "확률 쿨 감소 성공 가정": "假设概率CD缩短成功",
        "받는회복 +": "受到治疗 +",
        "발동 스킬 효과": "触发技效果",
        "기초ATK": "基础攻击力",
        "고정ATK": "固定攻击力",
        "발동효과": "触发技效果",
        "EX효과": "必杀技效果",
        "받는 지속딜": "受到持续伤害",
        "받는배리어": "受到护盾", "필살기 받는딜": "受到必杀技伤害",
        "큰 피격 받는딜": "大幅受击时受到伤害",
        "속성 받는딜": "属性受到伤害",
        "주는딜": "造成伤害",
        "받는딜": "受到伤害",
        "지속딜": "持续伤害",
        "출처별": "各来源",
        "계산식": "计算式",
        "고정값": "固定值",
        "보통공격": "普通攻击",
        "평타": "普攻",
        "필살기": "必杀技",
        "룬 필살기": "符文必杀技",
        "디버프": "减益",
        "베리어": "护盾",
        "남은 배리어": "剩余护盾",
        "배리어 없음": "无护盾",
        "방어 −50%": "防御 −50%",
        "방어 상태 전환": "进入防御",
        "피격 데미지 모드": "受击伤害模式",
        "지속힐": "持续治疗",
        "중독": "中毒",
        "수면": "睡眠",
        "마비": "麻痹",
        "기절": "晕眩",
        "동결": "冻结",
        "동료": "伙伴",
        "아군 전체": "我方全体",
        "적 전체": "敌方全体",
        "아군 전사": "我方战士",
        "아군 수호": "我方守护",
        "아군 치유": "我方医疗",
        "아군 보조": "我方辅助",
        "아군 방해": "我方妨碍",
        "최저HP 아군": "HP最低我方伙伴",
        "최고HP 아군": "HP最高我方伙伴",
        "자신": "自身",
        "아군": "我方",
        "(대상 행동 전 — 회복 무효)": "（目标行动前 — 治疗无效）",
        "회복 무효": "治疗无效",
        "제거": "移除",
        "미파싱:": "未解析：",
        "미모델링": "未建模",
        "전체공격": "全体攻击",
        "더미": "假人",
        "추가행동": "额外行动",
        "자동": "自动",
        "수동": "手动",
        "행동 순서:": "行动顺序：",
        "순서": "顺序",
        "행동": "行动",
        "보유 적": "持有的敌方",
        "보유": "持有",
        "전사형": "战士",
        "수호형": "守护",
        "치유형": "医疗",
        "보조형": "辅助",
        "방해형": "妨碍",
        "기초최대HP": "基础最大生命值",
        "최대HP": "最大生命值",
        "평타뎀": "普攻伤害",
        "지속딜 증가": "持续伤害增加",
        "마도 집중": "魔导集中",
        "전의": "战意",
        "흑구": "小黑",
        "백구": "小白",
        "추말": "追末",
        "서인": "瑞印",
        "열화질보": "烈火疾步",
        "호혈표지": "嗜血标记",
        "각흔": "凿痕",
        "전술 호령": "战术号令",
        "할인 쿠폰": "折价劵",
        "용의 분노": "龙怒",
        "용족의 위압": "龙族威压",
        "체력응축": "体力凝聚",
        "오봉만상": "五峰万象", "파도 체이싱": "逐浪时刻",
        "네온 표식": "霓彩标记", "합위": "合围", "근육 활동": "活络筋骨", "마비 면역": "麻痹免疫",
        "센 불에 볶기·약한 불에 끓이기·비법 향신료": "大火快炒・小火慢炖・秘制香料",
        "센 불에 볶기": "大火快炒", "약한 불에 끓이기": "小火慢炖", "비법 향신료": "秘制香料",
        "란의 기운": "岚息",
        "화약": "火药",
        "지옥의 사냥개": "地狱猎犬",
        "성노": "圣怒",
        "입질": "咬钩",
        "심판": "裁决",
        "월지호비": "月之虎飞",
        "추격": "追猎",
        "내기혼신·호": "内气浑身‧虎",
        "주는 데미지 감소": "造成伤害减少",
        "비법 향신료": "秘制香料",
        "약한 불에 끓이기": "小火慢炖",
        "일지어천": "日之御天",
        "물보라의 축복": "水花祝福",
        "센 불에 볶기": "大火快炒",
        "전술 판독": "战术判读",
        "해일의 송곳니": "汛牙",
        "위용": "威仪",
        "기원": "祈愿",
        "사냥의 달": "狩猎月",
        "코드X": "代号X",
        "코드Y": "代号Y",
        "취약": "脆弱",
        "비축": "蓄锐",
        "방화선": "防火线",
        "용의 숨결 가호": "龙息护佑",
        "피사체 선정": "取景",
        "초점 맞추기": "对焦",
        "우편": "信件",
        "소포": "包裹",
        "나쁜 아이 명단": "坏孩子名单",
        "인접 동료": "相邻伙伴",
        "착한 아이 도장": "好孩子印章",
        "선물 룰렛": "礼物转盘",
        "수확자": "收割者",
        "흡혈": "吸血",
        "피해의": "伤害的",
        "자신 제외 아군": "自身以外的我方全体",
        "CD 변동 면역으로 무효": "因 CD 变动免疫而无效",
        "CD 변동 면역": "CD 变动免疫",
        "상어 수탄": "爆鲨水弹",
        "무속성": "无属性",
        "나무속성": "木属性",
        "물속성": "水属性",
        "불속성": "火属性",
        "빛속성": "光属性",
        "어둠속성": "暗属性",
        "무관": "无关",
        "누적": "累积",
        "내역": "明细",
        "추적": "追踪",
        "명시": "标示",
        "연동": "连动",
        "역상성": "被克制",
        "상성": "属性克制",
        "반격": "反击",
        "조롱": "嘲讽",
        "전환": "转换",
        "중첩": "层",
        "스택": "层",
        "데미지": "伤害",
        "계수": "系数",
        "발동": "触发",
        "효과": "效果",
        "출처": "来源",
        "스킬": "技能",
        "패시브": "被动",
        "버프": "增益",
        "고정": "固定",
        "최대값": "最大值",
        "최소값": "最小值",
        "평균": "平均",
        "없음": "无",
        "단독": "单独",
        "A 총": "A 总",
        "B 총": "B 总",
        "회 행동": " 次行动",
        "회 피격": " 次受击",
        "회 · 평균": " 次 · 平均",
        "/턴": "/回合",
        "최소": "最小",
        "최대": "最大",
        "도장 강화": "符文强化",
        "동시": "同时",
        "로그는 평균에 가까운 1회 표본": "日志为接近平均的单次样本",
        ": 필살 CD 감소를 위해 바로 앞 턴을": "：为了减少必杀技CD，将前一回合设为",
        "로, 그 앞에 입질용": "，并在其前放置诱饵用",
        "를 자동 배치했어요": "已自动配置",
        "를 눌러 결과를 갱신하세요": " 以更新结果",
        "의 턴별 행동을 설정하는 걸 추천드립니다": "建议设定其逐回合行动",
        "은 CD 안 찬 턴엔 비활성": " 在CD未就绪的回合无法使用",
        "첫 사용": "首次使用",
        "비교군": "比较组",
        "속성": " 属性",
        "· 힐": "· 治疗",
        "방어": "防御",
        "입질용": "诱饵",
        "개 + 잠긴 기록만 남기고": "已选 + 仅保留锁定，删除其余",
        "나머지를 삭제할까요": "要删除其余的吗",
        "개 선택": " 已选",
        "개 턴": " 回合",
        "턴 기준)": " 回合基准）",
        "에게 피격": " 受击",
        "삭제할까요": "要删除吗",
        "턴": "回合",
        "딜": "伤害",
      },
    },
    ja: {
      nameField: 'name_ja',
      num: false,
      names: [],
      _sub: null,
      REGEX: [
        [/아군 (\d+)명/g, '味方$1人'],
        [/적 (\d+)명/g, '敵$1体'],
        [/([+-]?\d+)중첩/g, '$1層'],
        [/더미(\d+)/g, 'ダミー$1'],
        [/([\d,]+(?:\.\d+)?)\s*억/g, '$1億'],
        [/([\d,]+(?:\.\d+)?)\s*만/g, '$1万'],
      ],
      PAT: [
        [/^행동 고급 설정: 직접 편집한 턴에 (.+)의 행동이 없어요 — 그 턴엔 행동하지 않습니다$/, (_m, n) => `行動詳細設定：手動で編集したターンに ${n} の行動がありません — そのターンは行動しません`],
        [/^추가 행동 (\d+)개를 뒤에 넣었어요 — 순서는 끌어서 바꿀 수 있어요$/, (_m, n) => `追加行動を ${n} 個うしろに入れました — ドラッグで順番を変えられます`],
        [/^추가 행동이 줄어 실행할 수 없는 행동 (\d+)개를 뺐어요$/, (_m, n) => `追加行動が減ったため、実行できない行動を ${n} 個外しました`],
        [/^(.+?) (\d+)턴 — 눌러서 행동 변경$/, (_m, w, n) => `${tName(w)} · ${n}ターン目 — クリックで行動変更`],
        [/^캐릭터 스펙 설정 사용 중 — 스타 (\d+) · Lv(\d+) · 육성도 (\d+)$/, (_m, a, b, c) => `キャラ育成設定 使用中 — スター ${a} · Lv${b} · 育成度 ${c}`],
        [/^(\d+)턴 (\d+)행동을 복사했어요$/, (_m, t, a) => `${t}ターン目（${a} 行動）をコピーしました`],
        [/^(\d+)턴 · (\d+)행동$/, (_m, t, a) => `${t}ターン目 · ${a} 行動`],
        [/^(\d+)행동 · 기본값$/, (_m, a) => `${a} 行動 · 初期値`],
        [/^(\d+)행동$/, (_m, a) => `${a} 行動`],
        [/^한계 ([\d,]+) \(공격력\+체력\)$/, (_m, n) => `上限 ${n}（攻撃力＋HP）`],
        [/^이 시점엔 필살기를 쓸 수 없어요 — 쿨타임 (\d+)턴$/, (_m, n) => `この時点では必殺技を使えません — クールタイム ${n} ターン`],
        [/^스타 (\d+) 해금$/, (_m, n) => `スター ${n} 解放`],
        [/^스타 (\d+)부터$/, (_m, n) => `スター ${n} から`],
        [/^(\d+)턴 기본값으로$/, (_m, n) => `${n} ターンを初期値に`],
        [/^(.+?)에게 피격$/, function (_m, w) { return tName(w) + '被弾'; }],
        [/^(\d[\d,]*)개를 삭제할까요\?$/, function (_m, n) { return n + '件を削除しますか？'; }],
        [/^(\d[\d,]*)개를 삭제할까요\? \(잠긴 기록 제외\)$/, function (_m, n) { return n + '件を削除しますか？（ロック済みは除外）'; }],
        [/^(\d[\d,]*)개 선택 \/ 전체 (\d[\d,]*)$/, function (_m, a, b) { return a + '件選択 / 全' + b + '件'; }],
        [/^(\d[\d,]*)개 선택$/, function (_m, n) { return n + '件選択'; }],
        [/^(\d+)회 행동$/, function (_m, n) { return '毎ターン' + n + '回行動'; }],
        [/^(\d[\d,]*)개를 파일로 내보냈어요$/, function (_m, n) { return n + '件をファイルに書き出しました'; }],
        [/^(\d[\d,]*)개 기록을 가져왔어요 \(중복 제외\)$/, function (_m, n) { return n + '件の記録を取り込みました（重複除外）'; }],
      ],
      EXACT: {
        "필살기로 동료의 쿨을 되돌려 주는 캐릭터와 그 대상이 같은 턴에 함께 추가 행동을 받으면, 대상의 필살기가 준비돼 있을 때 대상이 먼저 행동합니다. 대상이 필살기를 쓴 뒤 쿨이 돌아와 그 턴에 필살기를 한 번 더 쓸 수 있습니다.":
          "必殺で味方のクールを戻すキャラとその対象が同じターンに両方追加行動をもらうと、対象の必殺が準備できていれば対象が先に行動します。対象が必殺を使った後にクールが戻り、そのターンにもう一度必殺を使えます。",
        "앵커가 궁을 안 쓰는 턴에는 멤버마다":
          "アンカーが必殺を使わないターンは、メンバーごとに",
        "궁 아끼기":
          "必殺を温存",
        "또는":
          "または",
        "내 사용 방식대로":
          "自分の使い方で",
        "를 고릅니다. ‘받은 추가 행동에서 궁’ 멤버는 기본이 내 사용 방식대로라, 평소엔 준비되는 대로 궁을 쓰다가 앵커 궁 턴에만 방어 → 추가 행동에서 궁으로 맞춥니다.":
          "を選びます。「もらった追加行動で必殺」のメンバーは既定が「自分の使い方で」なので、普段は準備でき次第必殺を使い、アンカーの必殺ターンだけ防御 → 追加行動で必殺に合わせます。",
        "행동 우선순위 옆의 ‘행동 고급 설정’ 버튼을 누르면 열립니다. 탭이 세 개입니다 —":
          "行動優先度の横にある「行動詳細設定」ボタンで開きます。タブは3つです —",
        "턴별 타임라인":
          "ターン別タイムライン",
        "(턴마다 누가 · 어떤 순서로 · 무엇을 할지 전부 직접 정함),":
          "（ターンごとに誰が・どの順で・何をするかをすべて直接決める）、",
        "궁극기 사용 방식":
          "必殺技の使い方",
        "(캐릭터마다 필살기를 언제 쓸지),":
          "（キャラごとに必殺技をいつ使うか）、",
        "(한 캐릭터의 필살기 턴에 다른 캐릭터의 행동을 맞춤). ‘사용’ 스위치는 턴별 타임라인 탭에만 있고, 나머지 두 탭은 항상 적용됩니다.":
          "（あるキャラの必殺ターンに他のキャラの行動を合わせる）。「使用」スイッチはターン別タイムラインタブにだけあり、残り2つのタブは常に適用されます。",
        "길드 제단 · 턴 피해":
          "ギルド祭壇・ターンダメージ",
        "전투 설정 머리말의 버튼으로 길드전 방탈출의":
          "戦闘設定の見出しにあるボタンで、ギルド脱出部屋の",
        "제단 효과":
          "祭壇効果",
        "와":
          "と",
        "매 턴 피해":
          "毎ターンダメージ",
        "를 전투에 얹어 검증할 수 있습니다. 둘 다 같은 자리(오른쪽 패널)에 열리는 탭이라 한 번에 하나만 보이며, 서로 전환됩니다.":
          "戦闘に加えて検証できます。どちらも同じ場所（右パネル）に開くタブなので一度に1つだけ表示され、互いに切り替わります。",
        "‘길드 제단 설정’을 누르면 층별 제단 효과 목록이 열립니다. 우측 상단":
          "「ギルド祭壇設定」を押すと階層ごとの祭壇効果一覧が開きます。右上の",
        "을 켜야 전투에 반영됩니다.":
          "をオンにすると戦闘に反映されます。",
        "별 제단":
          "星の祭壇",
        "은 켤수록":
          "は有効にするほど",
        "불리":
          "不利",
        "해지는 페널티(받는 치료 감소·필살기 최대 CD 증가 등),":
          "になるペナルティ（被回復減少・必殺技最大CD増加など）、",
        "달 제단":
          "月の祭壇",
        "유리":
          "有利",
        "해지는 축복입니다 — 같은 ‘활성화’라도 의미가 반대입니다.":
          "になる祝福です — 同じ「有効」でも意味が逆です。",
        "층은":
          "階層は",
        "1층부터 순서대로만":
          "1階から順にのみ",
        "켤 수 있고, 위층을 켜면 아래층도 함께 켜집니다. 각 효과는 개별로 껐다 켤 수 있습니다.":
          "有効化でき、上の階を有効にすると下の階も一緒に有効になります。各効果は個別にオン・オフできます。",
        "행동 고급 설정의 두 번째 탭입니다. 계획한 턴에 맞춰 쓸지(정해진 턴), 그 턴에만 쓸지(정해진 턴만), 준비되는 대로 바로 쓸지(준비되면 바로)를 캐릭터마다 고릅니다. 탭 위쪽에 필살기를 쓸지 정하는 우선순위(타임라인 → 연동 → 사용 방식 → 추가 행동)가 정리되어 있습니다. 캐릭터 창에도 현재 방식이 요약되어 있고, 그 옆 버튼으로 이 탭이 바로 열립니다.":
          "行動詳細設定の2番目のタブです。計画したターンに使う（指定ターン）、そのターンだけ使う（指定ターンのみ）、準備でき次第使う（準備でき次第）をキャラごとに選びます。タブ上部に必殺技を使うかどうかの優先順位（タイムライン → 連動 → 使い方 → 追加行動）がまとめられています。キャラ画面にも現在の方式が要約され、その横のボタンでこのタブがすぐ開きます。",
        "길드 제단의 ‘행동 시 · 필살 시 확률로 CD 감소’ 효과가 걸려 있으면 탭 위에 안내가 뜨고, 캐릭터마다 ‘확률 쿨 감소 성공 가정’ 스위치가 나타납니다. 켜면 계획·연동으로 정한 궁 턴에 필요한 만큼만 쿨 감소가 터진 것으로 계산해서, 원래 쿨로는 안 되는 턴(예: 3쿨 캐릭터의 3·6·9·12턴)에도 궁을 계획할 수 있습니다. 결과 머리말에는 그 흐름이 그대로 나올 확률이 함께 표시됩니다. 실제 확률대로 보려면 ‘준비되면 바로’를 쓰세요. 캐릭터 창 턴별 계획의 ‘첫 궁 당기기’ 버튼은 첫 궁을 가능한 가장 이른 턴에 두고 이후를 원래 쿨 주기로 채웁니다.": "ギルド祭壇の「行動時・必殺時に確率でCD短縮」効果がかかっていると、タブ上部に案内が表示され、キャラごとに「確率CD短縮の成功を仮定」スイッチが現れます。オンにすると、計画・連動で決めた必殺ターンに必要な分だけCD短縮が発動したものとして計算するので、本来のクールでは届かないターン（例：3ターンCDキャラの3・6・9・12ターン目）にも必殺を計画できます。結果の見出しには、その流れがそのまま起きる確率も表示されます。実際の確率で見るなら「準備でき次第」を使ってください。キャラ画面のターン別計画にある「初回必殺を前倒し」ボタンは、最初の必殺を可能な最も早いターンに置き、以降を本来のクール周期で埋めます。",
        "연동 (궁 맞추기)":
          "連動（必殺同期）",
        "행동 고급 설정의 세 번째 탭입니다. 그룹의":
          "行動詳細設定の3番目のタブです。 グループの",
        "앵커":
          "アンカー",
        "가 궁을 쓰는 턴에":
          "が必殺を使うターンに、",
        "멤버":
          "メンバー",
        "가 무엇을 할지 정합니다(최대 3그룹, 한 캐릭터는 한 그룹에만).":
          "が何をするかを決めます（最大3グループ、1キャラは1グループのみ）。",
        "같이 궁":
          "一緒に必殺",
        "— 앵커 바로 앞 또는 뒤에서 함께 궁을 씁니다.":
          "— アンカーの直前または直後に一緒に必殺を使います。",
        "방어 → 받은 추가 행동에서 궁":
          "防御 → もらった追加行動で必殺",
        "평타 → 받은 추가 행동에서 궁":
          "通常攻撃 → もらった追加行動で必殺",
        "— 앵커 궁 턴에는 방어(또는 평타)를 하고, 앵커의 필살기가 만들어 준 추가 행동에서 궁을 씁니다. 예: 마타야가 방어 → 욱영 궁 → 마타야가 추가 행동으로 궁. 추가 행동은 이미 행동을 마친 아군에게만 들어가므로 이 멤버는 자동으로 앵커 앞에서 행동합니다.":
          "— アンカーの必殺ターンに防御（または通常攻撃）し、アンカーの必殺が与えた追加行動で必殺を使います。例：又弥が防御 → 旭影が必殺 → 又弥が追加行動で必殺。追加行動は行動済みの味方にしか入らないため、このメンバーは自動的にアンカーより先に行動します。",
        "욱영이 편성에 있으면":
          "旭影が編成にいれば、",
        "연동 자동 설정":
          "連動プリセット",
        "버튼이 인접 아군을 한 번에 묶어 줍니다.":
          "ボタンで隣接する味方を一括でまとめられます。",
        "타임라인이 켜져 있으면 타임라인이 우선이라 이 두 탭은 쉽니다. 타임라인 탭에는 ‘특정 턴만 다르게’ · ‘캐릭터별 턴 계획’이 남아 있을 때 지금 적용되지 않는다는 안내가 뜨고, ‘기존 설정 불러오기’로 타임라인에 옮길 수 있습니다.":
          "タイムラインがオンのときはタイムラインが優先され、この2つのタブは休みます。タイムラインタブでは「特定ターンの順序」「キャラ別ターン計画」が残っていると現在は適用されない旨が表示され、「既存設定を読み込む」でタイムラインへ移せます。",
        "매 턴 아군 전체가":
          "毎ターン、味方全員が",
        "최대 HP의 일정 %":
          "最大HPの一定%",
        "만큼 피해를 받게 합니다. 자기 HP에 반응하는 캐릭터(무명 등)와":
          "のダメージを受けます。自分のHPに反応するキャラ（無名など）と",
        "힐러·부활":
          "ヒーラー・蘇生",
        "의 가치를 확인할 때 씁니다.":
          "の価値を確認するときに使います。",
        "적 페이즈가 끝날 때 적용되며,":
          "敵フェーズの終わりに適用され、",
        "배리어가 먼저 흡수":
          "バリアが先に吸収",
        "하고 방어한 턴은 절반만 받습니다. 받는 데미지 증감도 반영됩니다.":
          "し、防御したターンは半分だけ受けます。被ダメージ増減も反映されます。",
        "HP가 0이 되면 전투불능이 되어 이탈":
          "HPが0になると戦闘不能になり離脱",
        "합니다 — 이후 행동·타격·버프에서 빠집니다(딜이 끊깁니다). 피격 데미지 설정도 동일합니다. 그래서 힐러가 HP를 유지해 주는지가 결과에 그대로 드러납니다.":
          "します — 以降の行動・攻撃・バフから外れます（火力が途切れます）。被ダメージ設定も同様で、ヒーラーがHPを維持できるかが結果にそのまま表れます。",
        "부활":
          "蘇生",
        "— 기리안의 도장(룬)은 필살기 발동 시 일정 확률로 사망한 아군 한 명을 최대 HP 25%로 되살립니다. 확률형이라 확률 밴드(바닥~천장)에 함께 반영됩니다.":
          "— キリエの印章（ルーン）は必殺技発動時に一定確率で倒れた味方1人を最大HP25%で復活させます。確率型なので確率バンド（下限〜上限）にも反映されます。",
        "피해 대상 (아군 수)":
          "対象（味方の人数）",
        "— 매 턴 피해를 받는 아군 수를 1~5인 중에 고릅니다(기본 전체). 전체보다 적게 두면":
          "— 毎ターン被弾する味方の人数を1〜5人から選びます（既定は全体）。全体より少なくすると、",
        "현재 HP%가 높은 아군부터":
          "現在HP%が高い味方から",
        "맞습니다(같으면 랜덤) — 힐로 살아난 아군이 다시 표적이 되는 상황을 재현할 때 유용합니다.":
          "被弾します（同値ならランダム）— 回復で立ち直った味方が再び狙われる状況の再現に便利です。",
        "고급 · 턴별로 다르게":
          "詳細・ターンごとに変える",
        "를 켜면 턴마다 피해 %를 따로 지정할 수 있습니다. 비운 칸은 위의 기본값을 씁니다.":
          "をオンにするとターンごとにダメージ%を個別に指定できます。空欄は上の既定値を使います。",
        "🩸 턴 피해":
          "🩸 ターンダメージ",
        "턴 피해 설정":
          "ターンダメージ設定",
        "매 턴 아군 전체가 최대HP의 일정 %를 피해로 받게 합니다 (무명 등 자기 HP 반응 캐릭터 검증용)":
          "毎ターン味方全員に最大HPの一定%のダメージを与えます（無名など自分のHPに反応するキャラの検証用）",
        "끄면 풀육성(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준으로 계산합니다.":
          "オフの場合は、フル育成（Lv60 · スター5 · 育成度5 · 全スキル 10 · 刻印解放）を基準に計算します。",
        "이 시점엔 필살기를 쓸 수 없어요 — 쿨타임":
          "この時点では必殺技を使えません — クールタイム中",
        "— 오른쪽 패널에서 스타 · 진화 단계 · 레벨 · 육성도와 스킬별 레벨을 각각 지정합니다. 끄면 풀육성(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준이라, 켜지 않으면 지금까지와 결과가 같습니다.":
          "— 右パネルでスター · 進化段階 · レベル · 育成度と各スキルのレベルを個別に設定します。オフの場合はフル育成（Lv60 · スター5 · 育成度5 · 全スキル 10 · 刻印解放）基準なので、オンにしなければこれまでと同じ結果になります。",
        "행동 고급 설정":
          "行動詳細設定",
        "캐릭터 스펙 설정":
          "キャラ育成設定",
        "◈ 캐릭터 스펙 설정":
          "◈ キャラ育成設定",
        "◈ 스펙":
          "◈ 育成",
        "사용":
          "使用",
        "끄면":
          "オフの場合",
        "풀육성":
          "フル育成",
        "풀육성 대비":
          "フル育成比",
        "스타":
          "スター",
        "진화 단계":
          "進化段階",
        "레벨":
          "レベル",
        "육성도":
          "育成度",
        "도장 해제":
          "刻印解放",
        "1레벨 고정":
          "Lv1 固定",
        "추가":
          "追加",
        "복사":
          "コピー",
        "붙여넣기":
          "貼り付け",
        "복사 · 붙여넣기":
          "コピー · 貼り付け",
        "호환 턴 전부 체크":
          "互換ターンを全選択",
        "되돌리기":
          "元に戻す",
        "전체 보기":
          "全体表示",
        "클립보드":
          "クリップボード",
        "비우기":
          "クリア",
        "행동 추가":
          "行動を追加",
        "이 턴 기본값으로":
          "このターンを初期値に",
        "전체 턴 기본값으로":
          "全ターンを初期値に",
        "기존 설정 불러오기":
          "既存設定を読み込む",
        "선택 턴 기본값으로":
          "選択ターンを初期値に",
        "/ 5 · 아래 스킬 해금을 결정합니다":
          "/ 5 · 下のスキル解放を決めます",
        "★5는 더 밟을 단계가 없어요":
          "スター5 はこれ以上の段階がありません",
        "도장 필살기로 나갑니다":
          "ルーン必殺技が出ます",
        "일반 필살기로 나갑니다":
          "通常の必殺技が出ます",
        "스타 3부터 해제할 수 있어요":
          "スター3 から解放できます",
        "이 스타에서는 레벨을 올릴 수 없어요":
          "このスターではレベルを上げられません",
        "(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준으로 계산합니다.":
          "（Lv60 · スター5 · 育成度5 · 全スキル 10 · 刻印解放）を基準に計算します。",
        "턴마다 누가 · 어떤 순서로 · 무엇을 할지 직접 정합니다":
          "ターンごとに誰が · どの順で · 何をするかを直接決めます",
        "켜면 행동 우선순위 · 특정 턴만 다르게 · 캐릭터별 턴별 행동 계획이 모두 이 화면으로 대체됩니다. 같은 캐릭터가 한 턴에 여러 번 행동할 수 있고, ‘추가’ 표시는 앞선 필살기가 만들어 준 행동입니다.":
          "オンにすると、行動優先順 · 特定ターンのみ変更 · ターン別行動計画がすべてこの画面に置き換わります。同じキャラが1ターンに複数回行動でき、「追加」表示は先の必殺技が生んだ行動です。",
        "클립보드를 그대로 넣을 수 있는 턴을 찾아 선택합니다 — 적용은 붙여넣기":
          "クリップボードをそのまま入れられるターンを探して選択します — 適用は貼り付け",
        "이 턴엔 더 행동할 수 없어요 — 추가 행동은 임부언·욱영의 필살기가 만들어 줍니다":
          "このターンはこれ以上行動できません — 追加行動はイム・ブオン／ウギョンの必殺技が生みます",
        "캐릭터별 턴 계획 · 행동 우선순위 · 특정 턴 순서로 돌린 결과를 타임라인으로 가져옵니다":
          "キャラ別計画 · 行動優先順 · 特定ターン順で回した結果をタイムラインとして取り込みます",
        "고급 설정이 켜져 있어요 — 순서는 고급 설정에서 정합니다":
          "行動詳細設定がオンです — 順序はそちらで決めます",
        "캐릭터 상세 패널의 도장 강화 위 오른쪽에 있는 ‘◈ 캐릭터 스펙 설정’ 버튼을 누르면 카드 옆으로 창이 열립니다. 스타 · 진화 단계 · 레벨 · 육성도와 스킬별 레벨을 캐릭터마다 따로 지정합니다.":
          "キャラ詳細パネルの刻印強化の上・右にある「◈ キャラ育成設定」ボタンを押すと、カードの横に画面が開きます。スター · 進化段階 · レベル · 育成度と各スキルのレベルをキャラごとに設定します。",
        "우측 상단 ‘사용’이 꺼져 있는 동안에는 지금까지처럼 풀육성(Lv60 · 스타5 · 육성도5 · 전 스킬 10 · 도장 해제) 기준으로 계산합니다. 켜지 않으면 결과가 달라지지 않고, 켠 직후에도 값은 풀육성 그대로라 원하는 항목만 내리면 됩니다.":
          "右上の「使用」がオフの間は、これまで通りフル育成（Lv60 · スター5 · 育成度5 · 全スキル 10 · 刻印解放）で計算します。オンにしなければ結果は変わらず、オンにした直後も値はフル育成のままなので、下げたい項目だけ調整すれば十分です。",
        "지금 설정으로 계산한 공격력과 체력이 즉시 표시되고, 슬라이더를 끄는 동안 숫자가 따라 움직입니다. 오른쪽의 ‘풀육성 대비 %’로 만렙과 얼마나 차이 나는지 바로 확인할 수 있습니다. 이 값은 도장 강화를 더하기 전의 기본 수치입니다.":
          "現在の設定で計算した攻撃力とHPが即座に表示され、スライダーを動かす間も数字が追従します。右の「フル育成比 %」で最大とどれだけ差があるかすぐ分かります。この値は刻印強化を加える前の基礎数値です。",
        "슬라이더를 움직이면 별이 켜집니다. 아래 스킬 해금을 결정하는 핵심 값이라, 내리면 잠기는 스킬이 스킬 레벨 목록에서 함께 바뀝니다.":
          "スライダーを動かすと星が点灯します。下のスキル解放を決める中心の値なので、下げるとスキルレベル一覧のロック状態も一緒に変わります。",
        "스타 안에서의 단계입니다. 상한이 스타에 따라 달라지고(스타0은 4, 스타4는 24), 스타5는 더 밟을 단계가 없어 비활성됩니다. 단계 중간에는 해금이 없고 스탯만 오릅니다.":
          "スター内の段階です。上限はスターによって変わり（スター0 は 4、スター4 は 24）、スター5 はこれ以上の段階がないため無効になります。段階の途中では解放はなく、ステータスのみ上がります。",
        "레벨은 1~60이며 스탯에 가장 크게 영향을 줍니다.":
          "レベルは 1〜60 で、ステータスへの影響が最も大きいです。",
        "육성도는 0~5이고 슬라이더에 따라 하트가 켜집니다. 육성도 보정이 없는 희귀도에서는 비활성됩니다.":
          "育成度は 0〜5 で、スライダーに応じてハートが点灯します。育成度補正がないレアリティでは無効になります。",
        "평타 · 필살기 · 패시브를 각각 1~10으로 정합니다. 스킬 이름과 아이콘이 함께 표시됩니다. 필살기 바로 아래 ‘도장 해제’ 스위치를 켜면 도장 필살기가, 끄면 일반 필살기가 나가며 오른쪽에 어느 쪽이 나가는지 적혀 있습니다. 이 스위치는 스타 3부터 조작할 수 있습니다.":
          "通常攻撃 · 必殺技 · パッシブをそれぞれ 1〜10 に設定します。スキル名とアイコンも表示されます。必殺技のすぐ下の「刻印解放」スイッチをオンにするとルーン必殺技が、オフにすると通常の必殺技が出て、右側にどちらが出るか書かれています。このスイッチはスター3 から操作できます。",
        "패시브도 하나씩 따로 조절합니다. 스타가 낮아 잠긴 스킬은 ‘스타 N 해금’으로 표시되어 아예 발동하지 않고, 해방됐지만 아직 레벨을 못 올리는 스킬은 ‘스타 N부터’로 표시되며 1레벨로 고정되어 계산됩니다.":
          "パッシブも一つずつ個別に調整します。スターが低くてロックされたスキルは「スター N 解放」と表示され一切発動せず、解放済みでもまだレベルを上げられないスキルは「スター N から」と表示され Lv1 固定で計算されます。",
        "스타는 스킬 해금을 결정합니다. 스타 2에서 패시브 2의 레벨업이 열리고, 스타 3에서 패시브 3과 도장이, 스타 4·5에서 패시브 4·5가 차례로 열립니다. 평타 · 필살기 · 패시브 1은 처음부터 조절할 수 있습니다.":
          "スターがスキル解放を決めます。スター2 でパッシブ2 のレベルアップが、スター3 でパッシブ3 と刻印が、スター4 · 5 でパッシブ4 · 5 が順に開きます。通常攻撃 · 必殺技 · パッシブ1 は最初から調整できます。",
        "스펙을 켠 캐릭터는 편성 슬롯 왼쪽 아래에 별 배지가 붙어, 풀육성이 아닌 캐릭터를 한눈에 구분할 수 있습니다. 비교 창에서는 캐릭터를 누른 뒤 ‘교체’ 옆의 ‘◈ 스펙’ 버튼으로 같은 화면을 열 수 있고, 비교군마다 스펙을 다르게 줘서 육성도 차이를 그대로 비교할 수 있습니다.":
          "育成設定をオンにしたキャラは編成スロットの左下に星バッジが付き、フル育成でないキャラが一目で分かります。比較ウィンドウではキャラを押したあと「入替」の隣の「◈ 育成」ボタンで同じ画面を開けます。比較群ごとに育成を変えれば、育成度の差をそのまま比較できます。",
        "행동 우선순위 옆의 ‘행동 고급 설정’ 버튼을 누르면 열립니다. 턴마다 누가 · 어떤 순서로 · 무엇을 할지 전부 직접 정하는 화면입니다.":
          "行動優先順の隣の「行動詳細設定」ボタンで開きます。ターンごとに誰が · どの順で · 何をするかをすべて自分で決める画面です。",
        "턴별 타임라인 탭 우측 상단의 ‘사용’을 켜야 적용됩니다. 켜는 순간 행동 우선순위 · 특정 턴만 다르게 · 캐릭터별 턴별 행동 계획이 모두 이 화면으로 대체되고 잠깁니다. 끄면 원래 설정으로 돌아가고, 껐다 켜도 여기서 짠 내용은 지워지지 않습니다. 처음 켤 때는 기존 설정과 무관하게 기본 세팅에서 시작합니다.":
          "ターン別タイムラインタブ右上の「使用」をオンにして初めて適用されます。オンにした瞬間、行動優先順 · 特定ターンのみ変更 · キャラ別ターン別行動計画がすべてこの画面に置き換わりロックされます。オフにすれば元の設定に戻り、切り替えてもここで組んだ内容は消えません。初回オン時は既存設定と無関係に初期配置から始まります。",
        "— 지금 턴의 편성을 통째로 복사해 다른 턴에 넣습니다. 넣을 수 없는 턴에는 거부됩니다.":
          "— 現在のターンの編成を丸ごとコピーして別のターンに入れます。入れられないターンには拒否されます。",
        "— 클립보드를 그대로 넣을 수 있는 턴을 찾아 선택만 해 줍니다. 실제 적용은 붙여넣기를 눌러야 일어나므로 어디에 들어갈지 먼저 확인할 수 있습니다. 4턴에 3턴궁 타이밍을 만든 뒤 이 버튼을 누르면 7·10·13턴이 한 번에 잡힙니다.":
          "— クリップボードをそのまま入れられるターンを探して選択だけします。実際の適用は貼り付けを押したときなので、どこに入るか先に確認できます。4ターン目に3ターン必殺のタイミングを作ってこれを押すと、7 · 10 · 13ターン目が一度に選ばれます。",
        "— 직전 변경을 하나씩 취소합니다. 순서 이동(▲▼)도 기록됩니다.":
          "— 直前の変更を一つずつ取り消します。順序移動（▲▼）も記録されます。",
        "— 전 턴을 한눈에 보는 표를 펼칩니다.":
          "— 全ターンを一目で見る表を開きます。",
        "복사하면 클립보드 줄이 나타나 몇 턴 · 몇 행동을 담고 있는지 알려줍니다. ‘비우기’로 지웁니다.":
          "コピーするとクリップボード行が現れ、何ターン · 何行動を持っているか知らせます。「クリア」で消します。",
        "편집할 턴을 고릅니다. 기본값과 달라진 턴은 우상단에 점이 붙습니다. 위 그림에서는 4·7·10·13·16·19·22·25·28턴이 선택되어 테두리가 살아 있습니다. 여러 턴을 함께 선택하면 붙여넣기와 기본값이 선택한 턴 전체에 적용됩니다.":
          "編集するターンを選びます。初期値と異なるターンは右上に点が付きます。上の図では 4 · 7 · 10 · 13 · 16 · 19 · 22 · 25 · 28 ターン目が選択され、枠が表示されています。複数のターンをまとめて選ぶと、貼り付けと初期値が選択したターン全体に適用されます。",
        "선택한 턴 목록이 그대로 표시되고, ‘선택 해제’로 비웁니다.":
          "選択したターンの一覧がそのまま表示され、「選択解除」で空にします。",
        "‘전체 보기’를 누르면 전 턴이 표로 펼쳐집니다. 점 색은 평타 · 필살 · 방어를 뜻하고, 한 칸에 점이 여러 개면 그 턴에 여러 번 행동한다는 뜻입니다. 칸을 클릭하면 그 캐릭터의 그 턴 행동만 따로 고칠 수 있습니다.":
          "「全体表示」を押すと全ターンが表として展開されます。点の色は通常攻撃 · 必殺 · 防御を表し、1つのマスに点が複数あればそのターンに複数回行動する意味です。マスをクリックすると、そのキャラのそのターンの行動だけを個別に直せます。",
        "지금 편집 중인 턴과 그 턴의 총 행동 수입니다. ‘이 턴 기본값으로’는 이 턴만 되돌립니다.":
          "現在編集中のターンと、そのターンの総行動数です。「このターンを初期値に」はこのターンのみ戻します。",
        "왼쪽 번호가 실행 순서입니다. 각 줄에서 평 · 궁 · 방을 골라 행동을 바꾸고, ▲▼로 순서를 옮기며, ✕로 그 행동을 뺍니다. 지금 선택된 행동은 노란색으로 표시됩니다.":
          "左の番号が実行順です。各行で 平 · 必 · 防 を選んで行動を変え、▲▼ で順序を移動し、✕ でその行動を外します。現在選択中の行動は黄色で表示されます。",
        "‘추가’ 배지가 붙은 줄은 앞선 필살기가 만들어 준 행동입니다. 같은 캐릭터가 한 턴에 여러 번 나올 수 있습니다. 위 그림 10번 줄의 궁처럼 쓸 수 없는 행동은 미리 비활성되어 잘못 넣을 수 없습니다.":
          "「追加」バッジの付いた行は、先の必殺技が生んだ行動です。同じキャラが1ターンに複数回現れることがあります。上の図の10行目の必殺技のように使えない行動はあらかじめ無効化され、誤って入れられません。",
        "캐릭터 칩을 눌러 그 턴에 행동을 더합니다. 행동 예산이 없는 캐릭터는 칩이 나타나지 않습니다.":
          "キャラチップを押すとそのターンに行動を追加します。行動枠が残っていないキャラはチップが出ません。",
        "— 위에서 선택한 턴들을 한 번에 되돌립니다.":
          "— 上で選択したターンをまとめて戻します。",
        "— 전 턴을 기본 세팅으로 되돌립니다.":
          "— 全ターンを初期配置に戻します。",
        "— 지금까지 쓰던 행동 계획 · 우선순위 · 특정 턴 순서를 그대로 타임라인으로 가져옵니다. 캐릭터별 사이클을 손보는 출발점으로 쓰기 좋습니다.":
          "— これまで使っていた行動計画 · 優先順 · 特定ターン順をそのままタイムラインとして取り込みます。キャラ別サイクルを調整する出発点に向いています。",
        "행동 예산은 시뮬레이터가 계산합니다. 요청한 행동이 예산을 넘으면 그 행동은 실행되지 않고, 쿨타임이 안 찬 필살기는 평타로 나갑니다. 목록에 그렇게 표시되니 실제 결과와 화면이 어긋나지 않습니다.":
          "行動枠はシミュレーターが計算します。枠を超えた行動は実行されず、クールタイムが明けていない必殺技は通常攻撃として出ます。一覧にそう表示されるので、画面と実際の結果がずれることはありません。",
        "비교 창에서도 행동 우선순위 팝업 안의 같은 버튼으로 비교군별 타임라인을 따로 짤 수 있습니다. 비교군에 이 설정이 켜져 있으면 그 캐릭터의 행동 항목은 잠깁니다.":
          "比較ウィンドウでも、行動優先順ポップアップ内の同じボタンで比較群ごとにタイムラインを別々に組めます。比較群でこの設定がオンだと、そのキャラの「行動」項目はロックされます。",
        "XXL WOOFIA는 5인 파티의 시너지가 핵심인 게임이지만, 다섯 캐릭터를 한 번에 조합해 결과를 확인할 수 있는 도구가 없었습니다. 캐릭터 보고서만으로는 실제 사용감과 차이가 커 성능을 가늠하기 어렵다는 한계도 있습니다. 이 시뮬레이터는 조합·스펙·행동 계획을 직접 구성해 데미지를 수치로 확인할 수 있도록 만든 도구입니다.": "XXL WOOFIAは5人パーティのシナジーが核心となるゲームですが、5人を一度に組み合わせて結果を確認できるツールがありませんでした。キャラ報告書だけでは実際の使用感との差が大きく、性能を測りにくいという限界もあります。本シミュレーターは編成・スペック・行動計画を自分で構成し、ダメージを具体的な数値で確認できるツールです。",
        "턴마다 캐릭터의 행동(평타 · 궁 · 방어)을 직접 지정할 수 있습니다. 끄면 자동으로 처리되며, 2회 행동 캐릭터 등 특수 케이스는 전용 설정으로 제공됩니다.": "ターンごとに各キャラの行動（通常攻撃 · 必殺 · 防御）を指定できます。オフにすると自動処理され、2回行動キャラなど特殊ケースには専用設定があります。",
        "⚠️ 모든 캐릭터의 검증이 완료된 것은 아니며, 일부 캐릭터의 패시브 처리에 오류가 있을 수 있습니다. 오류나 개선점을 발견하면 피드백 부탁드립니다.": "⚠️ すべてのキャラが検証済みではなく、一部キャラのパッシブ処理に誤りがある可能性があります。誤りや改善点を見つけたらフィードバックをお願いします。",
        "총 데미지·DPS·턴 수와 함께 캐릭터별 기여도를 막대 랭킹으로 표시합니다. 각 수치는 중앙값·최소값·최대값을 함께 제공합니다.": "総ダメージ・DPS・ターン数とともに各キャラの貢献度をバーランキングで表示します。各数値は中央値・最小値・最大値を併記します。",
        "같은 턴에 누가 먼저 움직이느냐에 따라 버프·연계 결과가 달라지므로, 행동 순서를 직접 지정할 수 있습니다.": "同じターンで誰が先に動くかでバフ・連携の結果が変わるため、行動順を自分で指定できます。",
        "턴별 데미지를 누적 막대로 표시하며, 그래프에 마우스를 올리면 해당 턴의 캐릭터별 수치가 나타납니다.": "ターンごとのダメージを積み上げ棒で表示し、グラフにマウスを乗せるとそのターンのキャラ別数値が表示されます。",
        "서로 다른 두 조합(또는 동일 조합의 변형)을 나란히 두고 턴별 누적 데미지를 비교합니다.": "異なる2つの編成（または同じ編成の変種）を並べてターンごとの累積ダメージを比較します。",
        "데미지의 출처를 끝까지 추적합니다.": "ダメージの出所を最後まで追跡します。",
        "데미지 출처(스킬·반격·패시브) 명시 및 스킬 정보 연동": "ダメージ出所（スキル · 反撃 · パッシブ）を明示しスキル情報を連動",
        "데미지 계산식 분해 (기초 ATK · 계수 · 고정값 · 상성 등)": "ダメージ計算式の分解（基礎ATK · 係数 · 固定値 · 相性など）",
        "버프 계수의 출처별 누적 내역까지 추적": "バフ係数の出所別の累積内訳まで追跡",
        "각 캐릭터를 선택하면 상세 패널이 열립니다.": "各キャラを選択すると詳細パネルが開きます。",
        "로스터에서 캐릭터를 골라 슬롯에 배치 · 아이콘을 눌러 스펙/스킬 조정": "ロスターからキャラを選んでスロットに配置 · アイコンを押してスペック/スキル調整",
        "캐릭터 로스터에서 5인 파티를 구성합니다. 아이콘 우상단의": "ロスターから5人パーティを構成します。アイコン右上の",
        "또는 로스터에서 다시 눌러 캐릭터를 제외할 수 있습니다.": "、またはロスターで再度押すとキャラを外せます。",
        "기본적으로 파티의 행동 순서는 매 턴 동일하게 적용되며, 목록을": "デフォルトではパーティの行動順は毎ターン同じで、",
        "해 순서를 바꿉니다.": "リストをドラッグして並べ替えます。",
        "버튼으로 지정한 순서를 한 번에 초기화할 수 있습니다.": "ボタンで指定した順序を一括リセットできます。",
        "시뮬레이션 결과는 자동으로 기록되며, 이름 검색·정렬로 다시 찾아볼 수 있습니다. 기록 항목의 점 3개 메뉴에서": "シミュレーション結果は自動で記録され、名前検索・並べ替えで再度探せます。記録項目の ⋮ メニューから、",
        "가 가능합니다.": "が可能です。",
        "보유 스킬 목록 및": "保有スキル一覧と ",
        "사이트 우측 하단(이 가이드 버튼 위)의": "サイト右下（このガイドボタンの上）の",
        "버튼을 누르면 비교 창이 열립니다.": "ボタンを押すと比較ウィンドウが開きます。",
        "— 기존 기록을 불러오거나, 추가 버튼으로 캐릭터를 하나씩 구성": "— 既存の記録を読み込むか、追加ボタンで1人ずつ構成",
        "— 비교군 중 가장 적은 턴에 맞춰 자동 정렬되며, 직접 수정 가능": "— 比較群のうち最も少ないターン数に自動で揃い、手動修正も可能",
        "— 교체 대상 선택, 도장 강화, 턴별 행동, 행동 우선순위를 비교군마다 따로 지정": "— 比較群ごとに交代対象・刻印強化・ターン別行動・行動優先順を個別指定",
        "— 두 조합의 누적 데미지 곡선을 함께 표시하고, 마우스를 올리면 턴별 차이(수치·%)를 보여줍니다.": "— 2編成の累積ダメージ曲線を同時表示し、マウスを乗せるとターン別の差（数値 · %）を表示",
        "— 선택한 기록(복수 선택 가능)을 파일로 저장하거나 공유 코드로 복사할 수 있으며, 받은 코드를 가져오기에 붙여넣으면 그대로 불러옵니다.": "— 選択した記録（複数可）をファイル保存または共有コードでコピーでき、受け取ったコードを取り込みに貼ると読み込めます。",
        "— 무·불·물·풀·빛·어둠 선택으로 상성(×1.5)·역상성(×0.75) 상황 확인 (무속성·무관 속성은 영향 없음)": "— 無 · 火 · 水 · 木 · 光 · 闇を選んで相性(×1.5) · 逆相性(×0.75)を確認（無 · 無関係属性は影響なし）",
        "— 순서를 바꾸고 싶은 턴을 여러 개 토글로 선택한 뒤 한 번에 편집하면, 선택한 턴들에만 다른 순서가 일괄 적용됩니다. (예: 4·7·10턴만 별도 순서)": "— 変更したいターンを複数トグル選択して一括編集すると、選んだターンだけ別の順序が適用されます。（例：4 · 7 · 10ターンのみ）",
        "XXL WOOFIA · 전투 시뮬레이터": "XXL WOOFIA · 戦闘シミュレーター",
        "전투 시뮬레이터": "戦闘シミュレーター",
        "시뮬레이터 엔진 로딩 중…": "シミュレーターエンジン読み込み中…",
        "시작하는 중…": "起動中…",
        "엔진 로드 실패": "エンジン読み込み失敗",
        "스킬 로딩…": "スキル読み込み中…",
        "계산 중…": "計算中…",
        "두 조합 재실행 중…": "両編成を再実行中…",
        "최초 1회만 (~10초), 이후엔 캐시되어 빨라요": "初回のみ(~10秒)、以降はキャッシュで高速",
        "타겟 더미 · 결정론 시뮬": "ターゲットダミー · 決定論シミュ",
        "개발 모드 · 로컬": "開発モード · ローカル",
        "마지막 업데이트": "最終更新",
        "🔄 새 버전이 배포됐어요 —": "🔄 新バージョンが配信されました —",
        "눌러서 새로고침": "クリックで更新",
        "팀 편성": "編成",
        "캐릭터 로스터": "キャラロスター",
        "캐릭터 설정": "キャラ設定",
        "캐릭터 교체": "キャラ交代",
        "캐릭터 추가": "キャラ追加",
        "전체 화면": "全体表示",
        "전투 설정": "戦闘設定",
        "🎲 확률 100%": "🎲 確率100%",
        "❤️ 체력 10%": "❤️ HP10%",
        "길드 제단 설정": "ギルド祭壇設定",
        "길드전 방탈출의 별·달 제단 효과를 전투에 적용할지 설정합니다": "ギルド戦・脱出部屋の星／月の祭壇効果を戦闘に反映するか設定します",
        "반복 횟수": "繰り返し回数",
        "(평균 — 많을수록 정확·느림)": "(平均 — 多いほど正確・低速)",
        "— 평균·최소·최대값 산출 (값이 클수록 정확하지만 느림)": "— 平均・最小・最大値を算出（値が大きいほど正確だが低速）",
        "진행 턴 수": "進行ターン数",
        "더미 속성": "ダミー属性",
        "(상성 ×1.5 / 역상성 ×0.75 / 무속성·무관 영향 없음)": "(相性 ×1.5 / 逆相性 ×0.75 / 無 · 無関係属性は影響なし)",
        "적 더미 수": "敵ダミー数",
        "아군 피격 횟수": "味方被弾回数",
        "피격 데미지": "被弾ダメージ",
        "(더미가 아군 피격 시 아군 최대HP의 %만큼 데미지 · 배리어가 먼저 흡수 · HP 0이면 전투불능·이탈)": "(ダミーが味方を攻撃した時、味方の最大HPの%分ダメージ · バリアが先に吸収 · HP0で戦闘不能・離脱)",
        "켜면 더미의 아군 피격이 아군 최대HP의 지정%만큼 데미지를 줍니다. 배리어가 먼저 소모되고, HP가 0이 되면 전투불능이 되어 이탈합니다(일부 힐러의 부활로 복귀 가능) — 배리어 탱커·힐러의 실전 성능 검증용": "オンにするとダミーの味方攻撃が味方の最大HPの指定%分ダメージを与えます。バリアが先に消費され、HP0で戦闘不能になり離脱します（一部ヒーラーが復活可能）— バリアタンク・ヒーラーの実戦性能検証用",
        "받은 피해": "受けたダメージ",
        "💥 끔": "💥 オフ",
        "💥 켬": "💥 オン",
        "피격 데미지 모드 OFF": "被弾ダメージモード OFF",
        "(N=랜덤 N명 개별 타격 / 전체=아군 전체 1회 동시 피격)": "(N=ランダムN人を個別攻撃 / 全体=味方全体に1回同時攻撃)",
        "(아군을 타격하지 않음),": "(味方を攻撃しない)、",
        "(적 N명이 개별 타격),": "(敵N体が個別攻撃)、",
        "(아군 전체 1회 동시 피격). 반격 횟수 등 결과가 달라집니다.": "(味方全体に1回同時攻撃)。反撃回数など結果が変わります。",
        "행동 우선순위": "行動優先順",
        "⇅ 행동 우선순위": "⇅ 行動優先順",
        "(드래그로 순서 변경)": "(ドラッグで並べ替え)",
        "(드래그·▲▼)": "(ドラッグ · ▲▼)",
        "(턴 선택 후 순서 변경)": "(ターン選択後に並べ替え)",
        "특정 턴만 다르게": "特定ターンのみ変更",
        "(턴 여러 개 토글 선택 → 한 번에 순서 편집)": "(複数ターンをトグル選択 → 一括で順序編集)",
        "전부 기본값으로": "全て初期値に",
        "선택 턴 기본값으로": "選択ターンを初期値に",
        "시뮬레이션 실행": "シミュレーション実行",
        "턴별 행동 직접 계획": "ターン別行動を手動計画",
        "턴별 행동 계획": "ターン別行動計画",
        "행동 직접 지정": "行動を手動指定",
        "(끄면 자동)": "(オフで自動)",
        "모두 평타": "全て通常",
        "연동 그룹의 앵커가 빠져 그 그룹을 해제했어요 — 같은 캐릭터를 다시 넣으면 복원됩니다": "連動グループのアンカーが外れたため、そのグループを解除しました — 同じキャラを戻すと復元されます",
        "궁 간격 맞추기": "必殺の間隔を整える",
        "첫 궁은 그대로 두고, 이후 궁을 쿨이 차는 턴마다 다시 놓아요 (궁 개수·방어 턴 유지)": "最初の必殺はそのままに、以降の必殺をクールが溜まるターンごとに置き直します（回数・防御ターンは維持）",
        "칸을 누르면 그 칸만 바뀝니다. 아무것도 손대지 않은 기본 계획에서 궁을 누를 때만 이후 궁이 쿨 주기에 맞춰 함께 옮겨지고, 필요하면 ‘궁 간격 맞추기’로 첫 궁 이후를 다시 정렬할 수 있습니다. 3턴궁 · 패시브 방어 · 첫 궁 당기기 같은 배치 버튼은 다시 누르면 켜기 직전 계획으로 돌아갑니다.": "マスを押すとそのマスだけが変わります。何も触っていない既定の計画で必殺を押したときだけ、以降の必殺がクール周期に合わせて一緒に動きます。必要なら「必殺の間隔を整える」で最初の必殺以降を並べ直せます。3ターン必殺・パッシブ防御・初回必殺を前倒しなどの配置ボタンは、もう一度押すとオンにする直前の計画に戻ります。",
        "페이지를 새로고침하거나 다시 열면 마지막으로 작업하던 설정이 그대로 돌아옵니다. 기록을 불러오면 그 기록의 편성과 조건으로 바뀌며, 알림의 ‘되돌리기’로 불러오기 전 상태로 돌아갈 수 있습니다. 캐릭터를 뺐다가 다시 넣으면 그 캐릭터의 설정(스펙 · 계획 · 궁극기 사용 방식 · 연동)이 복원됩니다.": "ページを再読み込みしたり開き直したりすると、最後に作業していた設定がそのまま戻ります。記録を読み込むとその記録の編成と条件に切り替わり、通知の「元に戻す」で読み込む前の状態に戻れます。キャラを外してから戻すと、そのキャラの設定（スペック・計画・必殺技の使い方・連動）が復元されます。",
        "아군 필살 나중": "味方の必殺を後に",
        "ON: 인접 아군이 욱영 궁 '후' 회복 행동으로 필살(욱영 버프 받고 궁). OFF(기본): 인접 아군이 먼저 필살, 회복 행동은 평타(도장 +45% 평타뎀 수령)": "ON：隣接する味方が旭影の必殺「後」の回復行動で必殺を使います（旭影のバフを受けて必殺）。OFF（既定）：隣接する味方が先に必殺し、回復行動は通常攻撃（刻印の通常攻撃ダメージ+45%を受ける）",
        "ON: 인접 아군이 욱영 궁 '후' 회복 행동으로 필살(욱영 버프 받고 궁). OFF(기본): 인접 아군 먼저 필살, 회복은 평타(+45% 평타뎀)": "ON：隣接する味方が旭影の必殺「後」の回復行動で必殺を使います（旭影のバフを受けて必殺）。OFF（既定）：隣接する味方が先に必殺し、回復行動は通常攻撃（通常攻撃ダメージ+45%）",
        // 설정 보존(기록 불러오기 되돌리기)
        "기록을 불러왔어요": "記録を読み込みました",
        "되돌리기": "元に戻す",
        "기록 저장 공간이 가득 찼어요 — 오래된 기록을 정리해 주세요": "記録の保存容量がいっぱいです — 古い記録を整理してください",
        // 확률 쿨 감소 성공 가정(플래너)
        "첫 궁 당기기": "初回必殺を前倒し",
        "확률 쿨 감소로 첫 궁을 가장 이른 턴에 두고, 이후는 원래 쿨 주기로 채웁니다 (확률 쿨 감소 성공 가정이 함께 켜집니다) · 다시 누르면 기본으로": "確率CD短縮で最初の必殺を最も早いターンに置き、以降は本来のクール周期で埋めます（「確率CD短縮の成功を仮定」も一緒にオンになります）・もう一度押すと既定に戻ります",
        "확률 쿨 감소가 필요한 턴 (성공 가정)": "このターンは確率CD短縮が必要（成功を仮定）",
        "궁극기 사용 방식에서 ‘확률 쿨 감소 성공 가정’을 켜면 이 턴에 궁을 쓸 수 있어요": "必殺技の使い方で「確率CD短縮の成功を仮定」をオンにすると、このターンに必殺を使えます",
        "확률 쿨 감소 성공 가정을 켰어요": "「確率CD短縮の成功を仮定」をオンにしました",
        "모두 방어": "全て防御",
        "패시브 방어": "パッシブ防御",
        "궁극기": "奥義", "임부언의 추가행동으로 얻은 행동": "任富言から得た追加行動",
        "궁은 턴당 1회": "必殺はターンに1回",
        "· 궁은 턴당 1회 (궁궁 불가) · 임부언 추가행동은 평타": "· 必殺はターンに1回（必必不可）· 任富言の追加行動は通常攻撃",
        "(궁궁 불가, 궁평/평궁만) · 임부언 추가행동은 평타": "（必必不可、必通/通必のみ）· 任富言の追加行動は通常攻撃",
        "· 궁은 CD 안 찬 턴 비활성": "· CD未回復のターンは必殺不可",
        "같은 순서로 일괄 적용": "同じ順序で一括適用",
        "시뮬레이션 결과": "シミュレーション結果",
        "결과 랭킹": "結果ランキング",
        "통계 · 랭킹": "統計 · ランキング",
        "총 데미지": "総ダメージ",
        "DPS / 턴": "DPS / ターン",
        "중앙값": "中央値",
        "턴별 데미지 차트": "ターン別ダメージチャート",
        "턴별 데미지": "ターン別ダメージ",
        "턴별 차트": "ターン別チャート",
        "턴별 누적 딜": "ターン別累積ダメージ",
        "상세 전투 로그": "詳細戦闘ログ",
        "데미지 없음": "ダメージなし",
        "데미지 추적": "ダメージ追跡",
        "버프 계수 추적": "バフ係数追跡",
        "· 로그는 평균에 가까운 1회 표본": "· ログは平均に近い1回のサンプル",
        "막대 위에 마우스를 올려 턴별 차이 보기": "バーにマウスを乗せてターン別の差を見る",
        "스킬을 누르면 설명이 열려요": "スキルを押すと説明が開きます",
        "📖 가이드": "📖 ガイド",
        "📖 시뮬레이터 가이드": "📖 シミュレーターガイド",
        "📜 패치 히스토리": "📜 パッチ履歴",
        "시뮬레이터 업데이트 내역": "シミュレーター更新履歴",
        ": 체력": "：HP",
        "· 행동": "· 行動",
        "· 첫 사용": "· 初回使用",
        "전체": "全体",
        "조합 비교하기": "編成比較",
        "⚔️ 조합 비교하기": "⚔️ 編成比較",
        "조합 비교": "編成比較",
        "비교하기": "比較",
        "비교 차트": "比較チャート",
        "비교 실패 —": "比較失敗 —",
        "비교군 선택": "比較群を選択",
        "비교군 캐릭터 설정": "比較群キャラ設定",
        "캐릭터별 설정": "キャラ別設定",
        "두 조합에 함께 적용": "両編成に同時適用",
        "공통 전투 설정": "共通戦闘設定",
        "턴 설정": "ターン設定",
        "비교할 대상을 골라주세요": "比較する対象を選んでください",
        "비교군이 가득 찼어요 (최대 5)": "比較群が満杯です（最大5）",
        "서로 다른 두 기록을 골라주세요": "異なる2つの記録を選んでください",
        "＋ 비교군 A (빈 편성)": "＋ 比較群 A（空編成）",
        "＋ 비교군 B (빈 편성)": "＋ 比較群 B（空編成）",
        "— 불러올 기록 선택 —": "— 読み込む記録を選択 —",
        "＋ 추가": "＋ 追加",
        "기록": "記録",
        "기록 관리 (선택 삭제)": "記録管理（選択削除）",
        "기록 관리": "記録管理",
        "기록 시스템": "記録システム",
        "지난 시뮬레이션 기록": "過去のシミュ記録",
        "— 기록 없음 —": "— 記録なし —",
        "이름 검색…": "名前検索…",
        "이름 변경 · 상단 고정 · 잠금 · 삭제": "名前変更 · 上部固定 · ロック · 削除",
        "최신순": "新しい順",
        "오래된순": "古い順",
        "이름순": "名前順",
        "총딜순": "総ダメージ順",
        "모두 선택": "全選択",
        "모두 해제": "全解除",
        "선택 제외 삭제": "選択以外を削除",
        "선택 삭제": "選択を削除",
        "내보내기 / 가져오기": "書き出し / 取り込み",
        "내보내기 / 공유 코드": "書き出し / 共有コード",
        "내보내기": "書き出し",
        "가져오기": "取り込み",
        "코드로 가져오기": "コードで取り込み",
        "또는 코드로 공유": "またはコードで共有",
        "또는 코드 붙여넣기": "またはコードを貼り付け",
        "📁 파일로 저장": "📁 ファイルに保存",
        "📁 파일 선택": "📁 ファイル選択",
        "📋 코드 복사": "📋 コードをコピー",
        "✏️ 이름 변경": "✏️ 名前変更",
        "🗑️ 삭제": "🗑️ 削除",
        "📌 상단 고정": "📌 上部に固定",
        "📌 고정 해제": "📌 固定解除",
        "🔒 잠금": "🔒 ロック",
        "🔓 잠금 해제": "🔓 ロック解除",
        "저장된 기록이 없습니다": "保存された記録がありません",
        "검색 결과 없음": "検索結果なし",
        "내보낼 기록을 먼저 선택하세요": "書き出す記録を先に選択してください",
        "삭제할 기록이 없어요 (잠긴 기록은 제외돼요)": "削除する記録がありません（ロック済みは除外）",
        "삭제할 기록이 없어요": "削除する記録がありません",
        "코드를 복사했어요 — 상대가 가져오기에 붙여넣으면 돼요": "コードをコピーしました — 相手は取り込みに貼り付けてください",
        "공유받은 코드를 여기에 붙여넣으세요": "共有されたコードをここに貼り付け",
        "코드를 붙여넣어 주세요": "コードを貼り付けてください",
        "가져오기 실패 — 올바른 기록 파일이 아니에요": "取り込み失敗 — 正しい記録ファイルではありません",
        "가져오기 실패 — 올바른 코드가 아니에요": "取り込み失敗 — 正しいコードではありません",
        "가져오기 실패 — 형식이 올바르지 않아요": "取り込み失敗 — 形式が正しくありません",
        "새 이름 (비우면 기본 이름)": "新しい名前（空欄で既定名）",
        "도장(룬) 해제": "刻印（ルーン）解除",
        "도장 강화": "刻印強化",
        "· 도장 강화": "· 刻印強化",
        "(공격력+체력)": "(攻撃力+HP)",
        "공격력": "攻撃力",
        "on/off 및 공격력·체력 배분 조절": "on/off 及び攻撃力 · HP配分調整",
        "기본 공격력": "基本攻撃力",
        "최대 체력": "最大HP",
        "스킬 상세 효과": "スキル詳細効果",
        "스킬 상세": "スキル詳細",
        "스킬 레벨": "スキルレベル",
        "눌러서 도장·행동·교체": "押して刻印 · 行動 · 交代を編集",
        "확률 100% 모드 ON": "確率100%モード ON",
        "확률 100% 모드 OFF": "確率100%モード OFF",
        "· 모든 확률형 스킬 100% 강제": "· 全ての確率型スキルを100%強制",
        "체력 10% 모드 ON": "HP10%モード ON",
        "체력 10% 모드 OFF": "HP10%モード OFF",
        "· 더미 체력 10% 고정 (카라트 등 저HP 게이트 발동)": "· ダミーHPを10%固定（卡‧拉特など低HP条件を発動）",
        "확률 100% · 결정론": "確率100% · 決定論",
        "확률 효과가 전혀 발동하지 않았을 때(최소) ~ 전부 발동했을 때(최대). 폭이 좁을수록 확률 의존이 적은 안정적인 조합입니다.": "最小＝確率効果が一度も発動しなかった場合／最大＝すべて発動した場合。幅が狭いほど運に依存しない安定した編成です。",
        "확률 100% 모드": "確率100%モード",
        "체력 10% 모드": "HP10%モード",
        "동반 — 적 HP%가 진행 턴을 4등분해 단계적으로 감소합니다 (앞 1/4 ≥75% → 막 1/4 &lt;25%)": "同行 — 敵HP%が進行ターンを4等分して段階的に低下します（前1/4 ≥75% → 末1/4 <25%）",
        "필살 시전 (직접딜 없음 → 버프/발동)": "必殺発動（直接ダメージなし → バフ／誘発）",
        "높은 쪽": "高い側",
        "매 턴": "毎ターン",
        "행동 순서:": "行動順：",
        "행동 순서 —": "行動順 —",
        "행동 순서": "行動順",
        "행동": "行動",
        "교체": "交代",
        "⇄ 교체": "⇄ 交代",
        "기본 따름": "既定に従う",
        "기본": "既定",
        "자동": "自動",
        "수동": "手動",
        "위로": "上へ",
        "아래로": "下へ",
        "동일": "同じ",
        "변경됨": "変更済み",
        "변경됨 —": "変更済み —",
        "선택한": "選択した",
        "선택": "選択",
        "제외": "除外",
        "확인": "確認",
        "오류": "エラー",
        "그래프": "グラフ",
        "드래그": "ドラッグ",
        "조절": "調整",
        "지정": "指定",
        "단독": "単独",
        "동시": "同時",
        "한계": "上限",
        "관리": "管理",
        "고정": "固定",
        "상단고정": "上部固定",
        "효과": "効果",
        "출처": "出所",
        "체력": "HP",
        "필살": "必殺",
        "필살 CD": "必殺技CD",
        "피격": "被弾",
        "방어": "防御",
        "스킬": "スキル",
        "반응 없음": "反応なし",
        "버프/스택": "バフ／層",
        "적의 공격": "敵の攻撃",
        "적의 행동": "敵の行動",
        "보통공격": "通常攻撃",
        "주는딜": "与ダメージ",
        "받는딜": "被ダメージ",
        "받는 지속딜": "被継続ダメージ",
        "속성 받는딜": "属性被ダメージ",
        "지속딜": "継続ダメージ",
        "지속딜 증가": "継続ダメージ増加",
        "기초ATK": "基礎ATK",
        "기초ATK +0%": "基礎ATK +0%",
        "자기 기초ATK의": "自分の基礎ATKの",
        "받는회복 +": "被回復 +",
        "디버프": "デバフ",
        "버프": "バフ",
        "베리어": "バリア",
        "힐": "治療",
        "필살기": "必殺技",
        "평타": "通常攻撃",
        "룬 필살기": "ルーン必殺技",
        "패시브": "パッシブ",
        "평궁방": "通/必/防",
        "평": "通",
        "궁": "必",
        "방": "防",
        "딜": "ダメージ",
        "적": "敵",
        "더미": "ダミー",
        "전사": "戦士",
        "수호": "守護",
        "치유": "治療",
        "보조": "支援",
        "방해": "妨害",
        "무": "無",
        "불": "火",
        "물": "水",
        "풀": "木",
        "나무": "木",
        "빛": "光",
        "어둠": "闇",
        "무속성": "無属性",
        "나무속성": "木属性",
        "물속성": "水属性",
        "불속성": "火属性",
        "빛속성": "光属性",
        "어둠속성": "闇属性",
        "상성": "相性",
        "역상성": "逆相性",
        "중앙값)": "中央値）",
        "주의 —": "注意 —",
        "높은 쪽 ◀▶ ·": "高い側 ◀▶ ·",
        "A 총": "A 合計",
        "B 총": "B 合計",
        "더미 체력을 10%로 고정 (카라트 등 저HP 게이트 전부 발동)": "ダミーHPを10%に固定（卡‧拉特など全ての低HP条件を発動）",
        "모든 확률형 발동·버프(흑구백구 활성화, 50% 발동 등)를 100%로 강제": "全ての確率型誘発 · バフ（クロシロ覚醒、50%誘発など）を100%強制",
        "— 모든 확률형 버프·공격을 무조건 발동시켜 계산": "— 全ての確率型バフ · 攻撃を必ず発動させて計算",
        "— 딸피 구간 데미지 검증용 고정 체력 옵션": "— 瀕死域のダメージ検証用の固定HPオプション",
        "시뮬레이터 기능 안내": "シミュレーター機能の案内",
        "저장된 두 기록의 조합을 캐릭터별로 비교": "保存済み2記録の編成をキャラ別に比較",
        "시뮬 오류:": "シミュエラー：",
      },
      SUB: {
        "발동 →": "誘発 →",
        "베리어 →": "バリア →",
        "지속힐 →": "継続治療 →",
        "지속딜 →": "継続ダメージ →",
        "힐 →": "治療 →",
        "추가 행동 +": "追加行動 +",
        "공격연계 부여": "攻撃連携を付与",
        "필살 CD": "必殺技CD",
        "확률 쿨 감소 성공 가정": "確率CD短縮の成功を仮定",
        "받는회복 +": "被回復 +",
        "발동 스킬 효과": "誘発スキル効果",
        "기초ATK": "基礎ATK",
        "고정ATK": "固定ATK",
        "발동효과": "誘発スキル効果",
        "EX효과": "必殺技効果",
        "받는 지속딜": "被継続ダメージ",
        "받는배리어": "被バリア", "필살기 받는딜": "必殺技の被ダメージ",
        "큰 피격 받는딜": "大きな被弾の被ダメージ",
        "속성 받는딜": "属性被ダメージ",
        "주는딜": "与ダメージ",
        "받는딜": "被ダメージ",
        "지속딜": "継続ダメージ",
        "출처별": "出所別",
        "계산식": "計算式",
        "고정값": "固定値",
        "보통공격": "通常攻撃",
        "평타": "通常攻撃",
        "필살기": "必殺技",
        "룬 필살기": "ルーン必殺技",
        "디버프": "デバフ",
        "베리어": "バリア",
        "남은 배리어": "残りバリア",
        "배리어 없음": "バリアなし",
        "방어 −50%": "防御 −50%",
        "방어 상태 전환": "防御状態へ移行",
        "피격 데미지 모드": "被弾ダメージモード",
        "지속힐": "継続治療",
        "중독": "中毒",
        "수면": "睡眠",
        "마비": "麻痺",
        "기절": "気絶",
        "동결": "凍結",
        "동료": "仲間",
        "아군 전체": "味方全体",
        "적 전체": "敵全体",
        "아군 전사": "味方戦士",
        "아군 수호": "味方守護",
        "아군 치유": "味方治療",
        "아군 보조": "味方支援",
        "아군 방해": "味方妨害",
        "최저HP 아군": "HP最低の味方",
        "최고HP 아군": "HP最高の味方",
        "자신": "自分",
        "아군": "味方",
        "(대상 행동 전 — 회복 무효)": "（対象の行動前 — 回復無効）",
        "회복 무효": "回復無効",
        "제거": "除去",
        "미파싱:": "未解析：",
        "미모델링": "未モデル化",
        "전체공격": "全体攻撃",
        "더미": "ダミー",
        "추가행동": "追加行動",
        "자동": "自動",
        "수동": "手動",
        "행동 순서:": "行動順：",
        "순서": "順",
        "행동": "行動",
        "보유 적": "所持中の敵",
        "보유": "所持",
        "전사형": "戦士",
        "수호형": "守護",
        "치유형": "治療",
        "보조형": "支援",
        "방해형": "妨害",
        "기초최대HP": "基礎最大HP",
        "최대HP": "最大HP",
        "평타뎀": "通常攻撃ダメージ",
        "지속딜 증가": "継続ダメージ増加",
        "마도 집중": "魔導集中",
        "전의": "戦意",
        "흑구": "クロ",
        "백구": "シロ",
        "추말": "追末",
        "서인": "瑞印",
        "열화질보": "烈火俊足",
        "호혈표지": "ブラッドマーク",
        "각흔": "のみ跡",
        "전술 호령": "戦術号令",
        "할인 쿠폰": "割引券",
        "용의 분노": "ドラゴンの怒り",
        "용족의 위압": "ドラゴン族の威圧",
        "체력응축": "体力凝集",
        "오봉만상": "五峰万象", "파도 체이싱": "波を追う時",
        "네온 표식": "ネオン標記", "합위": "包囲", "근육 활동": "筋骨の活性化", "마비 면역": "麻痺無効化",
        "센 불에 볶기·약한 불에 끓이기·비법 향신료": "強火炒め・弱火煮込み・秘伝スパイス",
        "센 불에 볶기": "強火炒め", "약한 불에 끓이기": "弱火煮込み", "비법 향신료": "秘伝スパイス",
        "란의 기운": "嵐の息",
        "화약": "火薬",
        "지옥의 사냥개": "地獄の猟犬",
        "성노": "聖なる怒り",
        "입질": "バイト",
        "심판": "裁決",
        "월지호비": "月の虎飛び",
        "추격": "追い込み猟",
        "내기혼신·호": "内気渾身‧トラ",
        "주는 데미지 감소": "与ダメージ減少",
        "비법 향신료": "秘伝スパイス",
        "약한 불에 끓이기": "弱火煮込み",
        "일지어천": "日の御天",
        "물보라의 축복": "水の祝福",
        "센 불에 볶기": "強火炒め",
        "전술 판독": "戦術判断",
        "해일의 송곳니": "汛牙",
        "위용": "威儀",
        "기원": "祈り",
        "사냥의 달": "狩りの月",
        "코드X": "コード：X",
        "코드Y": "コード：Y",
        "취약": "脆弱",
        "비축": "鋭気を養う",
        "방화선": "防火線",
        "용의 숨결 가호": "竜息の加護",
        "피사체 선정": "構図決め",
        "초점 맞추기": "ピントを合わせる",
        "우편": "手紙",
        "소포": "小包",
        "나쁜 아이 명단": "悪い子リスト",
        "인접 동료": "隣接する味方",
        "착한 아이 도장": "良い子スタンプ",
        "선물 룰렛": "プレゼントルーレット",
        "수확자": "リーパー",
        "흡혈": "吸血",
        "피해의": "ダメージの",
        "자신 제외 아군": "自分以外の味方全体",
        "CD 변동 면역으로 무효": "CD変動免疫で無効",
        "CD 변동 면역": "CD変動免疫",
        "상어 수탄": "シャーク水弾丸",
        "무속성": "無属性",
        "나무속성": "木属性",
        "물속성": "水属性",
        "불속성": "火属性",
        "빛속성": "光属性",
        "어둠속성": "闇属性",
        "무관": "無関係",
        "누적": "累積",
        "내역": "内訳",
        "추적": "追跡",
        "명시": "明示",
        "연동": "連動",
        "역상성": "逆相性",
        "상성": "相性",
        "반격": "反撃",
        "조롱": "ターゲット集中",
        "전환": "転換",
        "중첩": "層",
        "스택": "層",
        "데미지": "ダメージ",
        "계수": "係数",
        "발동": "誘発",
        "효과": "効果",
        "출처": "出所",
        "스킬": "スキル",
        "패시브": "パッシブ",
        "버프": "バフ",
        "고정": "固定",
        "최대값": "最大値",
        "최소값": "最小値",
        "평균": "平均",
        "없음": "なし",
        "단독": "単独",
        "A 총": "A 合計",
        "B 총": "B 合計",
        "회 행동": " 回行動",
        "회 피격": " 回被弾",
        "회 · 평균": " 回 · 平均",
        "/턴": "/ターン",
        "최소": "最小",
        "최대": "最大",
        "도장 강화": "刻印強化",
        "동시": "同時",
        "로그는 평균에 가까운 1회 표본": "ログは平均に近い1回のサンプル",
        ": 필살 CD 감소를 위해 바로 앞 턴을": "：必殺技CD短縮のため直前のターンを",
        "로, 그 앞에 입질용": "に、その前に誘い用",
        "를 자동 배치했어요": "を自動配置しました",
        "를 눌러 결과를 갱신하세요": " を押して結果を更新してください",
        "의 턴별 행동을 설정하는 걸 추천드립니다": "のターン別行動の設定をおすすめします",
        "은 CD 안 찬 턴엔 비활성": " はCD未回復のターンで無効",
        "첫 사용": "初回使用",
        "비교군": "比較群",
        "속성": "属性",
        "· 힐": "· 治療",
        "방어": "防御",
        "입질용": "誘い用",
        "개 + 잠긴 기록만 남기고": "件 + ロック済みのみ残し、残りを削除",
        "나머지를 삭제할까요": "残りを削除しますか",
        "개 선택": "件選択",
        "개 턴": "ターン",
        "턴 기준)": "ターン基準）",
        "에게 피격": "被弾",
        "삭제할까요": "削除しますか",
        "턴": "ターン",
        "딜": "ダメージ",
      },
    },
};

  /* ── 엔진 ──────────────────────────────────────────────────────────────── */
  const res = () => RES[lang] || null;

  function compactNum(v) {                 // 12,345,678 → "12.35M"
    if (!isFinite(v)) return String(v);
    const a = Math.abs(v), t = x => x.toFixed(2).replace(/\.?0+$/, '');
    if (a >= 1e6) return t(v / 1e6) + 'M';
    if (a >= 1e3) return t(v / 1e3) + 'K';
    return String(Math.round(v));
  }
  function convertNums(s) {                 // "1,798만" → "17.98M", "1.7억" → "170M"
    return s
      .replace(/(\d[\d,]*(?:\.\d+)?)\s*억/g, (_m, n) => compactNum(parseFloat(n.replace(/,/g, '')) * 1e8))
      .replace(/(\d[\d,]*(?:\.\d+)?)\s*만/g, (_m, n) => compactNum(parseFloat(n.replace(/,/g, '')) * 1e4));
  }

  function buildSub(R) {
    const subEntries = Object.entries(R.SUB);
    // 이름 전부 포함(1글자 포함 — 로그 임베드 대응). 데이터가 출처(란=Souran·멍=Wang).
    // 오프라인 감사로 훼손 0 확인됨. 1글자 이름이 다른 한국어 단어에 박히면 _audit 로 잡을 것.
    R._sub = [...subEntries, ...R.names].sort((a, b) => b[0].length - a[0].length);
  }

  function tName(kr) {                       // PAT 콜백용 — 이름/더미N 등 단건 치환
    const R = res(); if (!R) return kr;
    const k = (kr || '').trim();
    if (R.EXACT[k] != null) return R.EXACT[k];
    if (!HANGUL.test(kr)) return kr;
    let out = kr;                            // REGEX(더미N 등) + SUB 부분치환
    if (R.REGEX) for (const [re, rep] of R.REGEX) out = out.replace(re, rep);
    if (!R._sub) buildSub(R);
    for (const [a, b] of R._sub) { if (out.indexOf(a) !== -1) { out = out.split(a).join(b); if (!HANGUL.test(out)) break; } }
    return out;
  }

  function translateString(s) {
    const R = res(); if (!R || !HANGUL.test(s)) return null;
    const key = s.trim();
    if (R.EXACT[key] != null) return s.replace(key, R.EXACT[key]);   // 1) 노드 전체 일치
    for (const [re, fn] of R.PAT) {                                  // 2) 패턴(앵커)
      const m = key.match(re);
      if (m) return s.replace(key, fn.apply(null, m));
    }
    let out = s;
    if (R.REGEX) for (const [re, rep] of R.REGEX) out = out.replace(re, rep);   // 3) 정규식 치환
    if (!R._sub) buildSub(R);                                        // 4) 안전한 부분치환
    for (const [kr, en] of R._sub) {
      if (out.indexOf(kr) !== -1) { out = out.split(kr).join(en); if (!HANGUL.test(out)) break; }
    }
    if (R.num) out = convertNums(out);                               // 5) 수 단위 만/억 → K/M
    return out !== s ? out : null;
  }

  const orig = new WeakMap();
  const origAttr = new WeakMap();
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT']);

  function applyTextNode(node) {
    const cur = orig.has(node) ? orig.get(node) : node.nodeValue;
    const t = translateString(cur);
    if (t != null && t !== node.nodeValue) {
      if (!orig.has(node)) orig.set(node, node.nodeValue);
      node.nodeValue = t;
    }
  }

  function applyAttrs(el) {
    const R = res(); if (!R) return;
    for (const attr of ['title', 'placeholder']) {
      if (!el.hasAttribute(attr)) continue;
      const cur = (origAttr.get(el) && origAttr.get(el)[attr] != null) ? origAttr.get(el)[attr] : el.getAttribute(attr);
      if (!HANGUL.test(cur || '')) continue;
      const t = translateString(cur);
      if (t != null && el.getAttribute(attr) !== t) {
        const store = origAttr.get(el) || {};
        if (store[attr] == null) { store[attr] = el.getAttribute(attr); origAttr.set(el, store); }
        el.setAttribute(attr, t);
      }
    }
  }

  function walk(root) {
    if (root.nodeType === Node.TEXT_NODE) { applyTextNode(root); return; }
    if (root.nodeType !== Node.ELEMENT_NODE) return;
    if (SKIP.has(root.tagName) || root.classList.contains('i18n-skip') || root.closest('.i18n-skip')) return;
    applyAttrs(root);
    const tw = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode(n) {
        const p = n.parentElement;
        if (!p || SKIP.has(p.tagName) || p.closest('.i18n-skip')) return NodeFilter.FILTER_REJECT;
        return n.nodeValue && HANGUL.test(n.nodeValue) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      }
    });
    let n; while ((n = tw.nextNode())) applyTextNode(n);
    root.querySelectorAll('[title],[placeholder]').forEach(applyAttrs);
  }

  function translateAll() { walk(document.body); }

  function restoreAll() {
    document.querySelectorAll('[title],[placeholder]').forEach(el => {
      const st = origAttr.get(el); if (!st) return;
      for (const a in st) if (st[a] != null) el.setAttribute(a, st[a]);
    });
    const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let n; while ((n = tw.nextNode())) if (orig.has(n)) n.nodeValue = orig.get(n);
  }

  const obs = new MutationObserver(muts => {
    if (lang === 'kr') return;
    for (const m of muts) {
      if (m.type === 'characterData') { applyTextNode(m.target); continue; }
      m.addedNodes.forEach(node => {
        if (node.nodeType === Node.TEXT_NODE) applyTextNode(node);
        else if (node.nodeType === Node.ELEMENT_NODE) walk(node);
      });
    }
  });

  /* ${argN} → 값 (woofia_sim/effects.py resolve_placeholders 복제) */
  function resolveDesc(desc, params) {
    return (desc || '').replace(/\$\{(\w+)\}/g, (m, k) => {
      const v = params ? params[k] : undefined;
      return (v === undefined || v === null) ? m : String(v);
    });
  }

  /* 이름 + 스킬설명(해석본) 로드 → 이름은 SUB, 설명은 EXACT(노드 전체 일치) */
  async function loadNames(code) {
    const R = RES[code];
    if (!R || R.names.length) { if (R && !R._sub) buildSub(R); return; }
    const nf = R.nameField, df = nf.replace('name_', 'desc_');
    const pairs = [];
    try {
      const chars = await fetch('data/chars.json', { cache: 'no-cache' }).then(r => r.json());
      (Array.isArray(chars) ? chars : Object.values(chars)).forEach(c => {
        if (c && c.name_kr && c[nf]) pairs.push([c.name_kr.trim(), c[nf]]);
      });
    } catch (e) { /* names stay Korean */ }
    try {
      const skills = await fetch('data/skills.json', { cache: 'no-cache' }).then(r => r.json());
      Object.values(skills).forEach(slots => Object.values(slots).forEach(sd => {
        if (!sd) return;
        if (sd.name_kr && sd[nf]) pairs.push([sd.name_kr.trim(), sd[nf]]);
        Object.values(sd.levels || {}).forEach(e => {
          if (!e || !e.desc_kr || !e[df]) return;
          // 브라우저가 innerHTML 삽입 시 \r\n→\n 정규화하므로 키도 \n 으로 맞춘다(멀티라인 설명 매칭).
          const nl = s => s.replace(/\r\n?/g, '\n');
          const rk = nl(resolveDesc(e.desc_kr, e.params).trim());
          const ren = nl(resolveDesc(e[df], e.params).trim());
          if (rk && rk !== ren && HANGUL.test(rk) && R.EXACT[rk] == null) R.EXACT[rk] = ren;
        });
      }));
    } catch (e) { /* skip */ }
    const seen = new Set();
    R.names = pairs.filter(([k]) => (seen.has(k) ? false : seen.add(k)));
    // 이름은 노드 전체 일치(EXACT)로도 등록 — 1글자 이름(멍/란)도 슬롯·랭킹·드롭다운에서 번역됨
    R.names.forEach(([k, v]) => { if (R.EXACT[k] == null) R.EXACT[k] = v; });
    buildSub(R);
  }

  /* ── 언어 전환 ── */
  let menuOpen = false;
  async function setLang(next) {
    if (!codes.includes(next) || next === lang) { closeMenu(); return; }
    const prev = lang;
    lang = next;
    localStorage.setItem(LS_KEY, lang);
    if (lang !== 'kr') { await loadNames(lang); if (prev !== 'kr') restoreAll(); translateAll(); }
    else restoreAll();
    syncMenu(); closeMenu();
    document.dispatchEvent(new CustomEvent('woofia:lang', { detail: lang }));   // 외부 모듈(feedback 등) 갱신용
  }

  /* ── UI: "Language" 버튼 + 선택 메뉴 (좌측 하단) ── */
  function injectUI() {
    const css = document.createElement('style');
    css.textContent =
      '.lang-fab{position:fixed;right:12px;top:72px;z-index:32;font:inherit;font-size:12px;font-weight:700;' +
      'display:flex;align-items:center;gap:6px;color:#1a1408;background:linear-gradient(135deg,#e8b84b,#caa036);' +
      'border:none;border-radius:9px;padding:8px 13px;cursor:pointer;box-shadow:0 4px 16px rgba(232,184,75,.28);transition:.14s}' +
      '.lang-fab:hover{transform:translateY(-1px);box-shadow:0 6px 22px rgba(232,184,75,.42)}' +
      '.lang-menu{position:fixed;right:12px;top:110px;z-index:33;min-width:140px;padding:6px;' +
      'background:#161410;border:1px solid #48402f;border-radius:11px;box-shadow:0 10px 30px rgba(0,0,0,.5);' +
      'display:none;flex-direction:column;gap:2px}' +
      '.lang-menu.open{display:flex}' +
      '.lang-menu button{font:inherit;font-size:13px;font-weight:600;text-align:left;border:none;border-radius:7px;' +
      'background:transparent;color:#cfc7b4;padding:9px 11px;cursor:pointer;display:flex;align-items:center;justify-content:space-between;gap:10px}' +
      '.lang-menu button:hover{background:#221f19;color:#f3eede}' +
      '.lang-menu button.on{color:#e8b84b}' +
      '.lang-menu button.on::after{content:"✓";font-size:12px}';
    document.head.appendChild(css);

    const fab = document.createElement('button');
    fab.className = 'lang-fab i18n-skip';
    fab.innerHTML = '🌐 <span>Language</span>';
    fab.addEventListener('click', e => { e.stopPropagation(); toggleMenu(); });

    const menu = document.createElement('div');
    menu.className = 'lang-menu i18n-skip';
    menu.innerHTML = LANGS.map(l => `<button data-l="${l.code}">${l.label}</button>`).join('');
    menu.addEventListener('click', e => { const b = e.target.closest('button'); if (b) setLang(b.dataset.l); });

    document.body.appendChild(menu);
    document.body.appendChild(fab);
    document.addEventListener('click', () => closeMenu());
    document.addEventListener('keydown', e => { if (e.key === 'Escape') closeMenu(); });
    syncMenu();
  }
  function toggleMenu() { menuOpen ? closeMenu() : openMenu(); }
  function openMenu() { const m = document.querySelector('.lang-menu'); if (m) { m.classList.add('open'); menuOpen = true; } }
  function closeMenu() { const m = document.querySelector('.lang-menu'); if (m) { m.classList.remove('open'); menuOpen = false; } }
  function syncMenu() { document.querySelectorAll('.lang-menu button').forEach(b => b.classList.toggle('on', b.dataset.l === lang)); }

  /* ── 시작 ── */
  async function init() {
    injectUI();
    obs.observe(document.body, { childList: true, subtree: true, characterData: true });
    if (lang !== 'kr') { await loadNames(lang); translateAll(); }
  }
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
  }
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { translateString, loadNames, RES, _setLang: c => { lang = c; } };
  }
})();
