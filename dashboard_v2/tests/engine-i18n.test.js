/**
 * 엔진 문구 사전(engine_src.json + 언어별 frag.*) 계약: 하쿠이(10444) 필살 줄의 조각이 en/ja/zh 에서 한글 없이 옮겨진다.
 * 'CD 변동 면역'·'(CD 변동 면역으로 무효)' 는 임부언·하쿠이 필살과 제단 CD 변동이 면역에 막힐 때 나온다(번역은 가이드 gd.imm.* 용어와 같게).
 * 줄 앞의 행동 표기(필살·발동)는 로그 카드가 따로 그리므로 여기서는 '→' 뒤 본문만 본다.
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createI18n } from '../src/core/i18n.js';

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const rd = (f) => JSON.parse(fs.readFileSync(path.join(ROOT, 'i18n', f), 'utf8'));
const dicts = { kr: rd('kr.json'), en: rd('en.json'), ja: rd('ja.json'), zh: rd('zh.json'), engine: rd('engine_src.json') };
const LINES = [
  '자신 CD 변동 면역(5턴)',
  '자신 필살 CD -1 (CD 변동 면역으로 무효)',
  '자신 제외 아군 필살 CD -1',
  '자신 위용 +1중첩',
];
const HANGUL = /[가-힣]/;

for (const lang of ['en', 'ja', 'zh']) {
  test(`하쿠이 필살 줄 조각 → ${lang} 한글 잔여 없음`, async () => {
    const i18n = createI18n({ lang, dicts, storage: null, dev: false });
    await i18n.ready;
    for (const s of LINES) {
      const out = i18n.translateEngine(s);
      assert.ok(!HANGUL.test(out), `${lang}: '${s}' → '${out}'`);
    }
  });
}

test('가이드(gd.imm.li3)가 인용한 로그 문구 = 엔진 문구 번역(언어마다)', () => {
  for (const lang of ['kr', 'en', 'ja', 'zh']) {
    const quote = dicts[lang]['frag.cdImmuneVoid'];
    assert.ok(quote && dicts[lang]['gd.imm.li3'].includes(quote), `${lang}: '${quote}' 가 가이드 문장에 없음`);
  }
});

test('kr 은 면역 조각을 원문 그대로 둔다(다른 용어 교체 — 필살 CD → 필살기 CD — 만 적용)', async () => {
  const i18n = createI18n({ lang: 'kr', dicts, storage: null, dev: false });
  await i18n.ready;
  assert.equal(i18n.translateEngine(LINES[0]), LINES[0]);
  assert.ok(i18n.translateEngine(LINES[1]).endsWith('(CD 변동 면역으로 무효)'));
});

// 코드XY(10446): 전환 상태·취약·비축 스택명(게임 원문 번역) — 로그 '자신 코드X 전환' 등이 en/ja/zh 에서 한글 없이 옮겨진다.
const XY_LINES = ['자신 코드X 전환', '자신 코드Y 전환', '더미1 취약 +1중첩', '자신 비축 +1중첩'];
for (const lang of ['en', 'ja', 'zh']) {
  test(`코드XY 스택 줄 조각 → ${lang} 한글 잔여 없음`, async () => {
    const i18n = createI18n({ lang, dicts, storage: null, dev: false });
    await i18n.ready;
    for (const s of XY_LINES) {
      const out = i18n.translateEngine(s);
      assert.ok(!HANGUL.test(out), `${lang}: '${s}' → '${out}'`);
    }
  });
}

// 델라크로이(10448): 방화선·용의 숨결 가호 스택명(게임 원문 번역) — 로그 줄이 en/ja/zh 에서 한글 없이 옮겨진다.
const DELA_LINES = ['자신 방화선 +1중첩', '자신 방화선 제거', '자신 용의 숨결 가호 +1중첩', '자신 방화선 +5중첩'];
for (const lang of ['en', 'ja', 'zh']) {
  test(`델라크로이 스택 줄 조각 → ${lang} 한글 잔여 없음`, async () => {
    const i18n = createI18n({ lang, dicts, storage: null, dev: false });
    await i18n.ready;
    for (const s of DELA_LINES) {
      const out = i18n.translateEngine(s);
      assert.ok(!HANGUL.test(out), `${lang}: '${s}' → '${out}'`);
    }
  });
}

// 말폰(10447): 피사체 선정·초점 맞추기 스택명(게임 원문 번역) — 'Focus' 는 코드XY 비축과 같은 영문이라 한국어 키가 둘이다.
const MALPHON_LINES = ['자신 피사체 선정 +1중첩', '자신 초점 맞추기 +1중첩', '자신 피사체 선정·초점 맞추기 제거',
  '적 전체 받는 지속딜 +10%', '아군 전체 지속딜 증가 +8% 3턴'];
for (const lang of ['en', 'ja', 'zh']) {
  test(`말폰 스택 줄 조각 → ${lang} 한글 잔여 없음`, async () => {
    const i18n = createI18n({ lang, dicts, storage: null, dev: false });
    await i18n.ready;
    for (const s of MALPHON_LINES) {
      const out = i18n.translateEngine(s);
      assert.ok(!HANGUL.test(out), `${lang}: '${s}' → '${out}'`);
    }
  });
}

// 와그(10449): 우편·소포 스택명(게임 원문 번역) — 방어·필살기·다른 아군 공격 시 로그 줄이 en/ja/zh 에서 한글 없이 옮겨진다.
const WALKER_LINES = ['자신 우편 +3중첩', '자신 소포 +1중첩', '자신 우편 제거', '자신 소포 제거'];
for (const lang of ['en', 'ja', 'zh']) {
  test(`와그 스택 줄 조각 → ${lang} 한글 잔여 없음`, async () => {
    const i18n = createI18n({ lang, dicts, storage: null, dev: false });
    await i18n.ready;
    for (const s of WALKER_LINES) {
      const out = i18n.translateEngine(s);
      assert.ok(!HANGUL.test(out), `${lang}: '${s}' → '${out}'`);
    }
  });
}

// 방탈출 시즌 2 별의 제단 426: 엔진 능력치 이름 '발동 받는딜'(names.STAT_KR_LABEL) — '받는딜'·'발동' 보다 먼저(긴 조각 우선) 옮겨진다.
for (const lang of ['en', 'ja', 'zh']) {
  test(`발동 받는딜 조각 → ${lang} 한글 잔여 없음`, async () => {
    const i18n = createI18n({ lang, dicts, storage: null, dev: false });
    await i18n.ready;
    const out = i18n.translateEngine('발동 받는딜 -75%');
    assert.ok(!HANGUL.test(out), `${lang}: '${out}'`);
  });
}
test('kr: 발동 받는딜 → 용어집 문구(발동 스킬로 받는 데미지)', async () => {
  const i18n = createI18n({ lang: 'kr', dicts, storage: null, dev: false });
  await i18n.ready;
  assert.equal(i18n.translateEngine('발동 받는딜 -75%'), '발동 스킬로 받는 데미지 -75%');
});

// 클라우스(10450): 명단·도장·룰렛 스택명(게임 원문 번역) — 부여·감소·양쪽 제거 로그 줄이 en/ja/zh 에서 한글 없이 옮겨진다.
const KLAUS_LINES = ['적 2명 나쁜 아이 명단 +4중첩', '자신 제외 아군 착한 아이 도장 +2중첩', '인접 동료 착한 아이 도장 +1중첩',
  '자신 선물 룰렛 +2중첩', '선물 룰렛 -1중첩', '아군 전체 나쁜 아이 명단·착한 아이 도장 제거'];
const KLAUS_NAMES = { en: ['Naughty List', 'Good Kid Stamp', 'Gift Roulette'], ja: ['悪い子リスト', '良い子スタンプ', 'プレゼントルーレット'], zh: ['壞孩子名單', '好孩子印章', '禮物轉盤'] };
for (const lang of ['en', 'ja', 'zh']) {
  test(`클라우스 스택 줄 조각 → ${lang} 한글 잔여 없음`, async () => {
    const i18n = createI18n({ lang, dicts, storage: null, dev: false });
    await i18n.ready;
    for (const s of KLAUS_LINES) {
      const out = i18n.translateEngine(s);
      assert.ok(!HANGUL.test(out), `${lang}: '${s}' → '${out}'`);
    }
    assert.deepEqual(['나쁜 아이 명단', '착한 아이 도장', '선물 룰렛'].map((s) => i18n.translateEngine(s)), KLAUS_NAMES[lang]);
  });
}
