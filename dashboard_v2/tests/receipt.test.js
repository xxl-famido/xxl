/** core/receipt.js — 실제 엔진 결과(fixtures)의 모든 로그 줄을 펼쳐 곱한 값이 엔진 최종값과 맞는지. */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import { receiptOf, hitReceipt, incomingReceipt } from '../src/core/receipt.js';

// result_altar_s2: 방탈출 시즌 2 제단 24개 전부(426 발동 받는 데미지 −75% → takenTrig 행 · 1032 수호 자힐 · 1034), 받는 데미지 3%
const FIX = ['result_default.json', 'result_barrier.json', 'result_altar.json', 'result_altar_s2.json'].map(f => new URL(`../../tools/redesign/fixtures/${f}`, import.meta.url));

for (const url of FIX) {
  test(`실결과 ${url.pathname.split('/').pop()}: 계산 내역 = 엔진 값(설명되지 않은 차이 0)`, { skip: !existsSync(url) }, () => {
    const d = JSON.parse(readFileSync(url, 'utf8'));
    let n = 0; const bad = [];
    const check = (r, where) => { n++; if (!r.matched) bad.push(`${where}: ${r.computed} vs ${r.final}`); };
    for (const l of d.log) {
      const r = receiptOf(l);
      if (!r) continue;
      check(r, `${l.turn}턴 ${l.text}`);
      for (const c of (l.detail.barrierComp || [])) check(receiptOf({ detail: c.detail }), `${l.turn}턴 배리어 구성 ${c.src}`);
    }
    assert.ok(n > 50, `검사한 줄이 너무 적음: ${n}`);
    assert.deepEqual(bad, []);
  });
}

test('차이가 있으면 숨기지 않고 diff 행을 남긴다', () => {
  const r = hitReceipt({ act: 'x', base: 100, atkTotal: 100, baseAtk: [], atk: [], flat: [], skillPct: 100, dealt: [], eff: [], final: 150, elemMult: 1 });
  assert.equal(r.matched, false);
  assert.equal(r.rows.at(-1).kind, 'diff');
  assert.equal(r.rows.at(-1).mult, 1.5);
});

test('받는 데미지 0 하한: 일반×속성이 음수면 속성 줄에서 0으로 맞춘다', () => {
  const r = incomingReceipt({ raw: 1000, dmg: 0, taken: [{ v: -150 }], takenP: [{ v: 10 }], dealt: [], atkPct: [] });
  assert.equal(r.matched, true);
  assert.equal(r.rows.at(-1).running, 0);
});

test('큰 피격 받는 데미지(takenBig)는 별도 곱 행으로 엔진 값과 맞는다', () => {
  // 수호 3명 생명 방어선: 1000 × 0.9(받는 데미지 −10%) × 0.8(큰 피격 −20%) = 720
  const r = incomingReceipt({ raw: 1000, dmg: 720, taken: [{ v: -10 }], takenP: [], takenBig: [{ v: -20, over: 10 }], dealt: [], atkPct: [] });
  assert.equal(r.matched, true);
  assert.ok(r.rows.some(x => x.id === 'takenBig' && Math.abs(x.mult - 0.8) < 1e-9));
});

test('발동 스킬로 받는 데미지(takenTrig)는 받는 데미지 뒤 별도 곱 행 — 0 하한', () => {
  // 시즌 2 별의 제단 426: 1000 × 1.0(스킬) × 0.25(발동 받는 데미지 −75%) = 250
  const r = hitReceipt({ act: 'x', base: 1000, atkTotal: 1000, baseAtk: [], atk: [], flat: [], skillPct: 100, dealt: [], eff: [], takenTrig: [{ v: -75, by: 0, skill: '별 제단 2층' }], elemMult: 1, final: 250 });
  assert.equal(r.matched, true);
  assert.deepEqual(r.rows.map(x => x.id), ['base', 'skill', 'takenTrig']);
  const z = hitReceipt({ act: 'x', base: 1000, atkTotal: 1000, baseAtk: [], atk: [], flat: [], skillPct: 100, dealt: [], eff: [], takenTrig: [{ v: -150 }], elemMult: 1, final: 0 });
  assert.equal(z.matched, true, '−100% 아래는 0');
});

test('상성 ×1.5 · 수면 · 스킬 계수 순서', () => {
  const r = hitReceipt({ act: 'x', base: 1000, atkTotal: 1000, baseAtk: [], atk: [], flat: [], skillPct: 200, dealt: [{ v: 50 }], eff: [], elemMult: 1.5, sleepBonus: 20, final: 1000 * 2 * 1.5 * 1.5 * 1.2 });
  assert.deepEqual(r.rows.map(x => x.id), ['base', 'skill', 'dealt', 'elem', 'sleep']);
  assert.equal(r.matched, true);
});

test('열상(코드B): 기초 ATK(부여 시점) × 30% 고정 데미지 — 다른 배율 줄 없음', () => {
  // woofia_sim/engine.py _apply_dmg_taken_flat 의 detail 모양
  const d = { act: '열상', rider: '열상', target: '더미1', final: 8963.44, base: 25981, atkTotal: 29878.15, baseLabel: '기초ATK',
    baseAtk: [{ v: 15 }], atk: [], flat: [], skillPct: 30, skillId: 10306, skillName: '황혼 연사',
    dealt: [], effLabel: '', eff: [], effEx: [], takenG: [], takenP: [], takenEx: [], sleepBonus: 0, dotDealt: [], dotTaken: [], elemMult: 1 };
  const r = receiptOf({ detail: d });
  assert.deepEqual(r.rows.map(x => x.id), ['base', 'skill']);
  assert.equal(r.rows[0].label, '기초ATK');
  assert.equal(r.matched, true);
});

import { createFlatGrantIndex, categoryOf } from '../src/core/receipt.js';

test('고정 ATK 출처 → 부여 줄 추적: 실결과의 모든 고정 ATK 출처가 앞선 부여 줄을 찾는다', { skip: !existsSync(FIX[0]) }, () => {
  const d = JSON.parse(readFileSync(FIX[0], 'utf8'));
  const idx = createFlatGrantIndex(d.log);
  let n = 0; const miss = [];
  d.log.forEach((l, i) => {
    for (const c of ((l.detail && l.detail.flat) || [])) {
      n++;
      const g = idx.find(c, i);
      if (!g || g.index >= i || g.line.srcId !== c.by) miss.push(`${l.turn}턴 ${c.skill} ${c.v}`);
    }
  });
  assert.ok(n > 0, '고정 ATK 출처가 있는 타격이 없음 — fixture 확인');
  assert.deepEqual(miss, []);
});

test('분류: ATK·계수·주는 쪽·받는 쪽·상성·차이', () => {
  const ids = { baseAtk: 'atk', skill: 'skill', dealt: 'amp', eff: 'amp', takenP: 'recv', healRecv: 'recv', elem: 'elem' };
  for (const [id, cat] of Object.entries(ids)) assert.equal(categoryOf({ id, kind: 'mul' }), cat);
  assert.equal(categoryOf({ id: 'diff', kind: 'diff' }), 'diff');
});
