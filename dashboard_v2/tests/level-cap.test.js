/**
 * 레벨 상한 60 → 70 계약(2.7.1 — 2026-12-30 게임 업데이트).
 *   · 육성 설정이 꺼진 동료 = 최대 육성. 그 레벨은 스냅샷의 fullLv(만든 때의 상한), 없으면 60(2.7 까지의 기록·공유 코드).
 *   · 기록·공유 코드: 그때 레벨로 못박아 저장 당시 결과 재현. 초안(작업 중 상태): 꺼진 채 지금 상한(70)을 따라간다.
 *   · 도장 제련 한계는 레벨 61 부터 오른다 — 초안은 비율을 지켜 새 한계에 맞춘다.
 *   · 공유 코드: fullLv 는 기록 플래그 자리 → 코드 길이가 늘지 않고, 2.7 까지의 코드는 바이트 동일.
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { loadV1, CHARS as FIXTURE } from './helpers/v1.js';
import { slot, ID, rec, SPEC_A } from './helpers/samples.js';
import { createStore, KEYS } from '../src/core/store.js';
import { slotPayload } from '../src/core/payload.js';
import { SPEC, SPEC_FULL, SPEC_SLOTS, MAX_LEVEL, LEGACY_MAX_LEVEL, fullLvOf, isOldFull, teamFromSnap, sealLimitOf, snapSeal, fitSeal, specInv, specOn } from '../src/core/spec.js';
import * as C from '../src/core/codec.js';

const XL = 10303;
const HIGH = { [ID.ANUBIS]: 37500, [ID.IMBUEON]: 32600, [ID.MUMEI]: 37500, [XL]: 29340 };
const CHARS = Object.fromEntries(Object.entries(FIXTURE).map(([id, c]) => [id, HIGH[id] ? { ...c, sealLimitHigh: HIGH[id] } : c]));
const v1 = loadV1();
v1.exec(`CHARS = ${JSON.stringify(CHARS)};`);

const mem = (init = {}) => {
  const m = new Map(Object.entries(init));
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), m };
};
const newStore = (storage = mem()) => createStore({ storage, chars: CHARS });
const clone = (x) => JSON.parse(JSON.stringify(x));
const oldSnap = (team, extra = {}) => ({ team, turns: 30, dummies: '1', enemyHits: '5', dummyElement: '0', runs: 50, forceProc: false, hp10: false, turnOverrides: {},
  incomingOn: false, incomingPct: 0, advOn: false, altar: null, sync: null, turnDamage: null, turnPlans: {}, ...extra });
const seal = (atk, hp) => ({ sealOn: true, sealAtk: atk, sealHp: hp });
const payloadOf = (s) => slotPayload(s, 1, [s], 30, false);
const ALL10 = Object.fromEntries(SPEC_SLOTS.map((k) => [k, 10]));

/** 2.7 이 실제로 만든 공유 코드(그 버전 코덱으로 생성) — 아누비로스 · 임부언(제련 12,000/8,000) · 파미도 · 리카노 · 하니엘. */
const CODE_27 = '#eJw1irENwDAMw37xrEFyktq9xfD_bxQOUA4aKFYpnuAPzOB6M3cQRFVtqlFbxILGyadLkuP9vp53TzcWIdix7v4AmM0UXw';

test('상수: 상한 70 · 옛 상한 60 · 최대 육성 = 지금 상한', () => {
  assert.equal(MAX_LEVEL, 70);
  assert.equal(LEGACY_MAX_LEVEL, 60);
  assert.equal(SPEC_FULL.level, MAX_LEVEL);
  assert.equal(SPEC.MAX_LEVEL, MAX_LEVEL);
});

test('fullLvOf: 표지 없음·이상한 값 = 60, 지금 상한보다 높으면 지금 상한', () => {
  for (const v of [undefined, null, '', 'x', 0, -5, 59, 60, NaN]) assert.equal(fullLvOf({ fullLv: v }), 60, String(v));
  assert.equal(fullLvOf(null), 60);
  assert.equal(fullLvOf({ fullLv: 70 }), 70);
  assert.equal(fullLvOf({ fullLv: '70' }), 70);
  assert.equal(fullLvOf({ fullLv: 80 }), MAX_LEVEL, '더 높은 상한에서 만든 스냅샷');
});

test('페이로드: 꺼진 동료는 지금 상한을 실어 보낸다(엔진은 레벨이 없으면 60)', () => {
  const p = payloadOf(slot(ID.ANUBIS));
  assert.equal(p.specOn, false);
  assert.equal(p.level, MAX_LEVEL);
});

test('옛 기록: 꺼진 동료는 레벨 60 최대 육성으로 못박힌다 — 켠 동료는 그대로', () => {
  const st = newStore();
  assert.ok(st.applySnap(oldSnap([slot(ID.ANUBIS), slot(ID.MUMEI, { spec: SPEC_A(), rune: false }), slot(ID.IMBUEON, { spec: { on: false, ...SPEC_FULL, level: 60, lv: {} }, rune: false }), null, null])));
  const [a, b, c] = st.get().team;
  assert.deepEqual(a.spec, { on: true, level: 60, evo: 5, pevo: 0, compat: 5, lv: ALL10 });
  assert.equal(a.rune, true);
  assert.deepEqual(b.spec, SPEC_A(), '육성 설정을 켠 동료');
  assert.equal(b.rune, false);
  assert.equal(specInv(c).level, 60);
  assert.equal(c.rune, true, '꺼진 동료는 도장 잠금해제로 계산해 왔다');
  assert.deepEqual(payloadOf(a), { ...payloadOf(slot(ID.ANUBIS)), specOn: true, level: 60, evo: 5, pevo: 0, compat: 5, skillLevels: ALL10 });
  assert.equal(st.get().team.length, 5);
});

test('스펙 설정 이전 기록(스킬 레벨 공통값)은 레벨 60 으로 승격된다', () => {
  const [s] = teamFromSnap(oldSnap([slot(ID.ANUBIS, { skill: 7, rune: false }), null, null, null, null]));
  assert.equal(s.spec.level, 60);
  assert.equal(s.spec.lv.passive4, 7);
  assert.equal(s.rune, false);
});

test('새 기록: 기준 레벨을 싣고, 다시 열면 꺼진 채 그대로', () => {
  const st = newStore();
  st.team.setDefault();
  const snap = st.snapshot();
  assert.equal(snap.fullLv, MAX_LEVEL);
  const st2 = newStore();
  st2.applySnap(clone(snap));
  assert.ok(st2.get().team.every((s) => !specOn(s)));
  assert.deepEqual(st2.snapshot(), snap);
});

test('초안: 옛 초안의 꺼진 동료는 레벨 70 으로 이어지고 제련은 비율을 지켜 새 한계로 — 다음부터는 그대로', () => {
  const snap = oldSnap([slot(ID.ANUBIS), slot(ID.IMBUEON, seal(12000, 8000)), slot(XL, seal(18000, 0)), slot(ID.MUMEI, { spec: { ...SPEC_A(), level: 60 }, ...seal(23000, 0) }), null]);
  const history = [rec(clone(snap), 77)];
  const storage = mem({ [KEYS.draft]: JSON.stringify({ v: 1, rec: 77, snap, touched: [] }), [KEYS.history]: JSON.stringify(history) });
  const st = newStore(storage);
  assert.equal(st.init({ chars: CHARS }).source, 'draft');
  const [a, b, x, m] = st.get().team;
  assert.ok(!specOn(a) && !specOn(b) && !specOn(x));
  assert.equal(specInv(a).level, 70);
  assert.deepEqual([b.sealAtk, b.sealHp], [19600, 13000]);
  assert.deepEqual([x.sealAtk, x.sealHp], [29340, 0], '한계가 100 의 배수가 아닌 동료도 끝까지');
  assert.deepEqual([m.spec.level, m.sealAtk, m.sealHp], [60, 23000, 0], '레벨을 직접 정한 동료는 그대로');
  assert.equal(st.get().activeRecId, null, '결과가 달라진 초안은 옛 기록과 연결을 끊는다');
  const saved = JSON.parse(storage.getItem(KEYS.draft));
  assert.equal(saved.snap.fullLv, 70);
  const st2 = newStore(storage);
  st2.init({ chars: CHARS });
  assert.deepEqual(st2.snapshot(), st.snapshot(), '두 번째 새로고침부터는 그대로');
  // 새 기준으로 저장한 초안은 기록 연결이 유지된다
  st2.records.save(st2.snapshot(), { meta: { turns: 30, total: 5 }, team: st2.get().team });
  st2.saveDraft();
  const st3 = newStore(storage);
  st3.init({ chars: CHARS });
  assert.equal(st3.get().activeRecId, st2.get().activeRecId);
});

test('옛 초안이라도 모든 동료가 육성 설정을 켰으면 결과가 같으므로 기록 연결을 유지한다', () => {
  const snap = oldSnap([slot(ID.ANUBIS, { spec: SPEC_A() }), null, null, null, null]);
  const st = newStore(mem({ [KEYS.draft]: JSON.stringify({ v: 1, rec: 5, snap, touched: [] }), [KEYS.history]: JSON.stringify([rec(clone(snap), 5)]) }));
  st.init({ chars: CHARS });
  assert.equal(st.get().activeRecId, 5);
});

test('옛 기록 불러오기 → 되돌리기: 되돌리면 레벨 70 편성 그대로', () => {
  const st = newStore();
  st.team.setDefault();
  const before = st.snapshot();
  st.records.importJson([rec(oldSnap([slot(ID.MUMEI), null, null, null, null]), 9)]);
  const r = st.records.restore(9);
  assert.equal(specInv(st.get().team[0]).level, 60);
  st.records.revert(r.undo);
  assert.deepEqual(st.snapshot(), before);
});

test('초안: 육성 설정을 껐다 켠 적이 있는 동료는 다시 켤 때도 최대 레벨에서 시작한다 — 직접 낮춘 레벨은 남는다', () => {
  const off = (level) => ({ spec: { on: false, level, evo: 5, pevo: 0, compat: 5, lv: {} } });
  const snap = oldSnap([slot(ID.ANUBIS, off(60)), slot(ID.MUMEI, off(45)), null, null, null]);
  const [a, b] = teamFromSnap(snap, { followCap: true, chars: CHARS });
  assert.deepEqual([a.spec.on, a.spec.level, b.spec.on, b.spec.level], [false, 70, false, 45]);
  const [c] = teamFromSnap({ ...snap, fullLv: 70 }, { followCap: true, chars: CHARS });
  assert.equal(c.spec.level, 60, '새 상한에서 60 으로 정했다가 끈 값');
});

test('한 번에 올리기: 레벨만 60 인 최대 육성 동료만 Lv70 최대 육성으로, 되돌리기까지', () => {
  const st = newStore();
  st.applySnap(oldSnap([slot(ID.ANUBIS), slot(ID.IMBUEON, seal(12000, 8000)), slot(ID.MUMEI, { spec: SPEC_A(), rune: false }), slot(XL, { spec: { on: true, ...SPEC_FULL, level: 60, lv: { basicAtk: 9 } } }), null]));
  assert.deepEqual(st.get().team.map((s) => isOldFull(s)), [true, true, false, false, false]);
  assert.equal(st.team.oldFullCount(), 2);
  const before = st.snapshot(), others = clone(st.get().team.slice(2));
  const undo = st.team.raiseOldFull();
  const [a, b] = st.get().team;
  assert.ok(!specOn(a) && !specOn(b) && a.spec === undefined);
  assert.deepEqual([payloadOf(a).level, b.sealAtk, b.sealHp], [70, 19600, 13000]);
  assert.deepEqual(st.get().team.slice(2), others, '레벨이나 스킬을 직접 정한 동료는 그대로');
  assert.equal(st.team.oldFullCount(), 0);
  assert.equal(st.team.raiseOldFull(), null, '올릴 동료가 없으면 아무것도 하지 않는다');
  st.records.revert(undo);
  assert.deepEqual(st.snapshot(), before);
});

test('한쪽이 0 인 제련: 공유 코드에는 0 인 쪽이 빠져 있어도 새 한도로 오른다', async () => {
  const sealOf = (s) => { const p = payloadOf(s); return [p.sealAtk, p.sealHp]; };
  const code = await C.compressCode([rec(oldSnap([slot(ID.IMBUEON, seal(0, 20000)), slot(XL, seal(18000, 0)), null, null, null]), 1)]);
  const [{ snap }] = await C.decodeShare(code, CHARS);
  assert.deepEqual([snap.team[0].sealAtk, snap.team[1].sealHp], [undefined, undefined], '코덱은 0 을 생략한다');
  const st = newStore();
  st.applySnap(clone(snap));
  assert.deepEqual(st.get().team.slice(0, 2).map(sealOf), [[0, 20000], [18000, 0]], '열 때는 저장 당시 값 그대로');
  st.team.raiseOldFull();
  assert.deepEqual(st.get().team.slice(0, 2).map(sealOf), [[0, 32600], [29340, 0]], '올리기');
  const draft = newStore();
  draft.applySnap(clone(snap), { followCap: true });
  assert.deepEqual(draft.get().team.slice(0, 2).map(sealOf), [[0, 32600], [29340, 0]], '공유 코드로 연 채 남은 옛 초안');
});

test('공유 코드: 2.7 코드는 레벨 60 으로 열리고, 다시 만들어도 바이트가 같다', async () => {
  const [r] = await C.decodeShare(CODE_27, CHARS);
  assert.equal(r.snap.fullLv, undefined);
  assert.equal(await C.compressCode([r]), CODE_27);
  const st = newStore();
  st.applySnap(r.snap);
  assert.deepEqual(st.get().team.map((s) => specInv(s).level), [60, 60, 60, 60, 60]);
  assert.deepEqual([st.get().team[1].sealAtk, st.get().team[1].sealHp], [12000, 8000], '레벨 60 제련 값 그대로');
  // 연 편성을 다시 공유해도 전체 JSON 으로 물러나지 않는다
  const again = await C.compressCode([rec(st.snapshot(), 1)]);
  assert.equal(again[0], '$');
  const st2 = newStore();
  st2.applySnap((await C.decodeShare(again, CHARS))[0].snap);
  assert.deepEqual(st2.get().team.map((s) => specInv(s).level), [60, 60, 60, 60, 60]);
});

test('공유 코드: 새 스냅샷의 기준 레벨이 왕복하고, 코드 길이는 늘지 않는다 · 잠금/핀 유지', async () => {
  const st = newStore();
  st.team.setDefault();
  const snap = st.snapshot(), old = clone(snap); delete old.fullLv;
  const code = await C.compressCode([rec(snap, 1700000000000, { locked: true, pinned: true })]);
  const codeOld = await C.compressCode([rec(old, 1700000000000, { locked: true, pinned: true })]);
  assert.equal(code[0], '#');
  assert.ok(Math.abs(code.length - codeOld.length) <= 2, `${code.length} vs ${codeOld.length}`);
  const [r] = await C.decodeShare(code, CHARS);
  assert.equal(r.snap.fullLv, 70);
  assert.ok(r.locked && r.pinned);
  // 기록마다 따로 — 옛 기록과 새 기록을 한 코드에 담아도 섞이지 않는다
  const mixed = await C.decodeShare(await C.compressCode([rec(snap, 1), rec(old, 2)]), CHARS);
  assert.deepEqual(mixed.map((x) => x.snap.fullLv), [70, undefined]);
  // 타임라인이 든 '$' 코드도 같은 자리
  const [d] = await C.decodeShare(await C.compressCode([rec({ ...snap, pins: { 3: { 1: '방' } } }, 3)]), CHARS);
  assert.equal(d.snap.fullLv, 70);
});

test('공유 코드: 이 버전이 모르는 더 높은 상한 순번은 지금 상한으로, 목록 밖 값은 전체 JSON 으로', async () => {
  const st = newStore();
  st.team.setDefault();
  const packed = C.packRecords([rec(st.snapshot(), 1)], false);
  packed[0][3] = 5 << 2;
  assert.equal(C.unpackRecords(clone(packed), false, CHARS)[0].snap.fullLv, 70);
  const odd = await C.compressCode([rec({ ...st.snapshot(), fullLv: 65 }, 1)]);
  assert.equal(odd[0], '*');
  assert.equal((await C.decodeShare(odd, CHARS))[0].snap.fullLv, 65);
});

test('v1 == v2: 옛 기록 · 초안 · 새 기록 · 공유 코드', async () => {
  const snaps = [
    oldSnap([slot(ID.ANUBIS), slot(ID.IMBUEON, seal(12000, 8000)), slot(XL, seal(5000, 13000)), slot(ID.MUMEI, { spec: SPEC_A(), rune: false }), null]),
    oldSnap([slot(ID.ANUBIS, { spec: { on: false, ...SPEC_FULL, level: 60, lv: {} } }), slot(ID.MUMEI, { spec: { ...SPEC_A(), on: false } }), null, null, null]),
    oldSnap([slot(ID.ANUBIS, { skill: 7 }), slot(ID.IMBUEON, { spec: { on: false, ...SPEC_FULL, level: 60, lv: {} } }), null, null, null], { fullLv: 70 }),
    oldSnap([slot(ID.IMBUEON, { sealOn: true, sealHp: 20000 }), slot(XL, { sealOn: true, sealAtk: 18000 }), slot(ID.ANUBIS, { sealHp: 37500 }), null, null]),
  ];
  for (const snap of snaps) {
    for (const followCap of [false, true]) {
      v1.call('applySnap', snap, followCap);
      const st = newStore();
      st.applySnap(clone(snap), { followCap });
      assert.deepEqual(st.snapshot(), v1.eval('snapshot()'), `followCap=${followCap}`);
    }
    const r = [rec(snap, 1), rec({ ...snap, fullLv: 70 }, 2)];
    assert.equal(await C.compressCode(clone(r)), await v1.callAsync('compressCode', r));
  }
});

test('제련 한계: 레벨 61 부터 오른다 · 100 단위 · 한계가 100 의 배수가 아니면 마지막 칸은 한계', () => {
  const xl = CHARS[XL], xxl = CHARS[ID.IMBUEON];
  assert.deepEqual([60, 61, 70].map((l) => sealLimitOf(xxl, l)), [20000, 32600, 32600]);
  assert.deepEqual([1, 60, 61].map((l) => sealLimitOf(xl, l)), [18000, 18000, 29340]);
  assert.equal(sealLimitOf({ sealLimit: 23000 }, 70), 23000, 'sealLimitHigh 없는 옛 메타');
  assert.equal(sealLimitOf({}, 70), 20000);
  assert.deepEqual([-1, 0, 149, 150, 29299, 29300, 99999, NaN].map((v) => snapSeal(v, 29340)), [0, 0, 100, 200, 29340, 29340, 29340, 0]);
  assert.deepEqual([19949, 19999, 20000].map((v) => snapSeal(v, 20000)), [19900, 20000, 20000]);
  const s = slot(XL, seal(0, 18000));
  assert.deepEqual([fitSeal(s, xl).sealAtk, s.sealHp], [0, 29340]);
  assert.deepEqual(fitSeal(slot(XL), xl), slot(XL), '제련 값이 없으면 그대로');
  const z = slot(XL, seal(0, 0));
  assert.deepEqual([fitSeal(z, xl).sealAtk, z.sealHp], [0, 29340]);
  assert.deepEqual(fitSeal(slot(XL, { sealHp: 29340 }), xl), slot(XL, { sealAtk: 0, sealHp: 29340 }), '이미 맞는 값도 빠진 쪽은 0 으로 채운다');
});
