/**
 * 방탈출 제단 시즌 계약(2.6.1 — 시즌 2 맵 121~123 · 별 423~434 · 달 1023~1034).
 *   · 새 상태 = 진행 중 시즌(2). season 이 없는 기록·공유 코드·엔진 cfg = 시즌 1(그때 결과 재현).
 *   · 초안·woofia_altar 에 season 이 없으면(옛 저장) 진행 중 시즌으로 잇는다.
 *   · 시즌 1 페이로드·공유 코드는 예전과 바이트 동일(season 키·접두어 없음). 시즌 2 = season: 2 · 's2:' 접두어.
 *   · off 하나에 두 시즌 선택이 함께 남고(id 가 겹치지 않음), 페이로드는 그 시즌 그 층 id 만 싣는다.
 *   · 계획 모델: 최대 CD +1(402)은 시즌 1 뿐, 확률 CD 감소는 시즌 2 에서 3층 1034.
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { CHARS } from './helpers/v1.js';
import { slot, ID, rec } from './helpers/samples.js';
import { createStore, KEYS, altarFromSnap, altarDefaults } from '../src/core/store.js';
import { altarPayload } from '../src/core/payload.js';
import * as L from '../src/core/plan.js';
import * as C from '../src/core/codec.js';

const mem = (init = {}) => {
  const m = new Map(Object.entries(init));
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), m };
};
const newStore = (storage = mem()) => createStore({ storage, chars: CHARS });
const S1 = { 1: { on: true, off: [402, 1011] }, 2: { on: true, off: [] }, 3: { on: true, off: [] } };   // 시즌 1 기록 모양
const teamSnap = (extra = {}) => ({ team: [slot(ID.ANUBIS), slot(ID.FAMIDO), null, null, null], turns: 13, runs: 1, enemyHits: '5', ...extra });

test('새 상태는 진행 중 시즌 · altars.json current 와 같다', () => {
  assert.equal(L.ALTAR_SEASON_CUR, 2);
  assert.equal(altarDefaults().season, L.ALTAR_SEASON_CUR);
  const st = newStore();
  assert.equal(st.get().altar.season, L.ALTAR_SEASON_CUR);
  assert.equal(L.altarSeasonOf({ on: true }), L.ALTAR_SEASON_LEGACY, 'season 없는 페이로드 모양 = 시즌 1');
  assert.equal(L.altarSeasonOf({ season: 9 }), L.ALTAR_SEASON_LEGACY, '모르는 시즌 = 시즌 1');
});

test('페이로드: 시즌 1 은 season 없음(예전과 동일) · 시즌 2 는 season 2 · off 는 그 시즌 그 층 id 만', () => {
  const both = { on: true, floors: { 1: { on: true, off: { 402: true, 423: true, 1023: true } }, 2: { on: true, off: { 426: true, 1014: true } }, 3: { on: false, off: { 1034: true } } } };
  assert.deepEqual(altarPayload({ ...both, season: 1 }), { on: true, floors: { 1: { on: true, off: [402] }, 2: { on: true, off: [1014] }, 3: { on: false, off: [] } } });
  assert.deepEqual(altarPayload({ ...both, season: 2 }), { on: true, season: 2, floors: { 1: { on: true, off: [423, 1023] }, 2: { on: true, off: [426] }, 3: { on: false, off: [1034] } } });
  assert.equal(altarPayload({ ...both, on: false, season: 2 }), null);
  assert.deepEqual(altarPayload({ on: true, floors: { 1: { on: true, off: { 402: true } } } }).floors[1].off, [402], 'season 없는 상태 = 시즌 1');
});

test('계획 모델: 402(+1 CD)는 시즌 1 뿐 · 확률 CD 감소는 시즌 2 3층 1034', () => {
  const off402 = { 1: { on: true, off: { 402: true } }, 2: { on: true, off: {} }, 3: { on: true, off: {} } };
  assert.equal(L.cdPlusOf({ on: true, season: 1, floors: off402 }), 1);
  assert.equal(L.cdPlusOf({ on: true, season: 2, floors: off402 }), 0, '시즌 2 에는 402 가 없다');
  assert.deepEqual(L.altarProcCdActive({ on: true, season: 1, floors: off402 }), [1012, 1013]);
  assert.deepEqual(L.altarProcCdActive({ on: true, season: 2, floors: off402 }), [1034]);
  const floor3off = { 1: { on: true, off: {} }, 2: { on: true, off: {} }, 3: { on: false, off: {} } };
  assert.deepEqual(L.altarProcCdActive({ on: true, season: 2, floors: floor3off }), [], '3층을 안 쓰면 1034 없음');
  const unlit = { 1: { on: true, off: {} }, 2: { on: true, off: {} }, 3: { on: true, off: { 1034: true } } };
  assert.deepEqual(L.altarProcCdActive({ on: true, season: 2, floors: unlit }), [], '1034 미점등');
  assert.deepEqual(L.altarProcCdActive({ on: false, season: 2, floors: off402 }), [], '제단 OFF');
  const env = L.makeEnv({ chars: CHARS, altar: { on: true, season: 2, floors: off402 } });
  assert.equal(env.cdPlus, 0);
  assert.deepEqual(env.procIds, [1034]);
  assert.deepEqual(L.cdProcSources(CHARS[ID.ANUBIS], env), [{ on: 'act', amt: 1, ch: 30 }]);
});

test('setSeason: 시즌을 오가도 각 시즌 선택이 남고, 페이로드는 지금 시즌 것만', () => {
  const st = newStore();
  st.altar.setOn(true);
  st.altar.toggle(2, 426);                     // 시즌 2: 426 미점등(페널티)
  st.altar.setSeason(1);
  assert.equal(st.get().altar.season, 1);
  st.altar.toggle(1, 402);                     // 시즌 1: 402 미점등
  assert.deepEqual(st.buildCfg({ mode: 'run' }).altar, { on: true, floors: { 1: { on: true, off: [402] }, 2: { on: true, off: [] }, 3: { on: true, off: [] } } });
  assert.equal(st.env().cdPlus, 1);
  st.altar.setSeason(2);
  assert.deepEqual(st.buildCfg({ mode: 'run' }).altar, { on: true, season: 2, floors: { 1: { on: true, off: [] }, 2: { on: true, off: [426] }, 3: { on: true, off: [] } } });
  assert.equal(st.env().cdPlus, 0);
  assert.deepEqual(st.env().procIds, [1034]);
  st.altar.setSeason(7);                       // 모르는 값 → 진행 중 시즌
  assert.equal(st.get().altar.season, L.ALTAR_SEASON_CUR);
  const sum = L.summary.altar(st.get());
  assert.equal(sum.vars.season, 2);
  assert.equal(sum.vars.off, 1, '요약의 미점등 수는 지금 시즌 제단만 센다');
});

test('기록·공유 코드: season 없는 옛 기록 = 시즌 1 재현 · 시즌 2 기록은 시즌 2', () => {
  const st = newStore();
  assert.equal(st.get().altar.season, 2);
  st.applySnap(teamSnap({ altar: { on: true, floors: S1 } }));
  assert.equal(st.get().altar.season, 1, '옛 기록 → 시즌 1');
  assert.equal(st.env().cdPlus, 1);
  assert.deepEqual(st.snapshot().altar, { on: true, floors: S1 }, '다시 저장해도 시즌 1 모양 그대로');
  st.applySnap(teamSnap({ altar: { on: true, season: 2, floors: { 1: { on: true, off: [423] }, 2: { on: true, off: [] }, 3: { on: false, off: [] } } } }));
  assert.equal(st.get().altar.season, 2);
  assert.deepEqual(st.snapshot().altar, { on: true, season: 2, floors: { 1: { on: true, off: [423] }, 2: { on: true, off: [] }, 3: { on: false, off: [] } } });
  // 시즌 2 기록을 열어도 시즌 1 선택(402·1011)은 남아 있다 — 시즌 1 로 돌리면 그대로 보인다
  st.altar.setSeason(1);
  assert.deepEqual(st.buildCfg({ mode: 'run' }).altar.floors[1].off, [402, 1011]);
  // 제단 OFF 기록은 시즌을 바꾸지 않는다(켜짐만 끔)
  st.altar.setSeason(2);
  st.applySnap(teamSnap({ altar: null }));
  assert.equal(st.get().altar.on, false);
  assert.equal(st.get().altar.season, 2);
});

test('altarFromSnap: 다른 시즌 선택 보존 · 모르는 시즌 = fallback', () => {
  const prev = { on: true, season: 2, floors: { 1: { on: true, off: { 423: true, 402: true } }, 2: { on: true, off: {} }, 3: { on: true, off: {} } } };
  const a = altarFromSnap({ on: true, floors: { 1: { on: true, off: [1011] }, 2: { on: true, off: [] }, 3: { on: true, off: [] } } }, prev);
  assert.equal(a.season, 1);
  assert.deepEqual(a.floors[1].off, { 423: true, 1011: true }, '시즌 1 선택은 스냅샷 것으로, 시즌 2 선택(423)은 그대로');
  assert.equal(altarFromSnap({ on: true, season: 9, floors: S1 }, prev, 2).season, 2);
  assert.equal(altarFromSnap({ on: true, floors: S1 }, prev, 2).season, 2, '초안 경로 fallback');
});

test('공유 코드: 시즌 2 = "s2:" 접두어 · 왕복 동일 · 시즌 1 은 예전 문자열', async () => {
  const p2 = { on: true, season: 2, floors: { 1: { on: true, off: [423] }, 2: { on: true, off: [426, 1028] }, 3: { on: false, off: [] } } };
  assert.equal(C.encAltar(p2), 's2:2:423/426,1028/');
  assert.deepEqual(C.decAltar('s2:2:423/426,1028/'), p2);
  assert.equal(C.encAltar({ on: true, floors: S1 }), '3:402,1011//');
  assert.deepEqual(C.decAltar('3:402,1011//'), { on: true, floors: S1 });
  assert.equal(C.decAltar('s2:x'), null);
  const records = [rec({ ...teamSnap(), altar: p2 }, 41), rec({ ...teamSnap(), altar: { on: true, floors: S1 } }, 42)];
  const code = await C.compressCode(JSON.parse(JSON.stringify(records)));
  assert.equal(code[0], '$', '제단 기록은 $ 형식');
  const back = await C.decodeShare(code, CHARS);
  assert.deepEqual(back[0].snap.altar, p2);
  assert.ok(!('season' in back[1].snap.altar), '시즌 1 기록은 season 없이 돌아온다');
  // 공유 코드를 연 스토어: 시즌 2 기록 → 시즌 2, 시즌 1 기록 → 시즌 1
  const st = newStore();
  st.applySnap(back[0].snap);
  assert.equal(st.get().altar.season, 2);
  st.applySnap(back[1].snap);
  assert.equal(st.get().altar.season, 1);
});

test('새로고침: 옛 저장(season 없음)은 진행 중 시즌으로 · 시즌 1 을 고른 상태는 시즌 1 로', () => {
  const oldAltar = JSON.stringify({ on: true, floors: { 1: { on: true, off: { 402: true } }, 2: { on: true, off: {} }, 3: { on: true, off: {} } } });
  const oldDraft = JSON.stringify({ v: 1, rec: null, snap: { ...teamSnap(), altar: { on: true, floors: S1 } }, touched: [] });
  const a = newStore(mem({ [KEYS.altar]: oldAltar, [KEYS.draft]: oldDraft }));
  a.init({ chars: CHARS });
  assert.equal(a.get().altar.season, L.ALTAR_SEASON_CUR, '옛 초안·옛 제단 저장 → 시즌 2');
  assert.equal(a.get().altar.on, true);
  assert.deepEqual(a.get().altar.floors[1].off, { 402: true, 1011: true }, '시즌 1 선택은 off 에 남는다(시즌 1 로 돌리면 보임)');
  assert.equal(a.env().cdPlus, 0);
  // 시즌 1 을 골라 둔 상태: 초안(season 없음) + woofia_altar season 1 → 시즌 1
  const storage = mem();
  const b = newStore(storage);
  b.init({ chars: CHARS });
  b.altar.setOn(true);
  b.altar.setSeason(1);
  b.saveDraft();
  assert.deepEqual(Object.keys(JSON.parse(storage.getItem(KEYS.draft))), ['v', 'rec', 'snap', 'touched'], '초안 모양은 v1 과 같다');
  assert.equal(JSON.parse(storage.getItem(KEYS.altar)).season, 1);
  const c = newStore(storage);
  c.init({ chars: CHARS });
  assert.equal(c.get().altar.season, 1);
  // 시즌 2 상태도 그대로 이어진다
  c.altar.setSeason(2);
  c.saveDraft();
  const d = newStore(storage);
  d.init({ chars: CHARS });
  assert.equal(d.get().altar.season, 2);
});

test('쿨감 제단 스위치: 기본 = 시즌 1(피드백 재현) · 시즌 2 는 1034 만', () => {
  const st = newStore();
  const prev = st.altar.quickCd(true, 2);
  const a = st.get().altar;
  assert.equal(a.season, 2);
  assert.equal(st.altar.isQuickCd(), true);
  assert.deepEqual(L.altarProcCdActive(a), [1034]);
  assert.deepEqual(st.buildCfg({ mode: 'run' }).altar, { on: true, season: 2, floors: {
    1: { on: true, off: [1023, 1024, 1025] }, 2: { on: true, off: [1026, 1027, 1028, 1029] }, 3: { on: true, off: [1030, 1031, 1032, 1033] } } });
  st.altar.toggle(3, 1030);
  assert.equal(st.altar.isQuickCd(), false);
  st.altar.restore(prev);
  assert.deepEqual(st.get().altar, prev);
  st.altar.quickCd(true);
  assert.equal(st.get().altar.season, 1);
  assert.deepEqual(st.env().procIds, [1012, 1013]);
});

test('조건 되돌리기 경로: apply 에 season 을 넘기면 시즌이 유지된다(cond.js restore)', () => {
  const st = newStore();
  st.altar.setOn(true);
  st.altar.toggle(3, 433);
  const snap = JSON.parse(JSON.stringify(st.get().altar));
  st.altar.setOn(false);
  st.altar.apply({ on: snap.on, season: snap.season, floors: Object.fromEntries(Object.entries(snap.floors).map(([f, v]) => [f, { on: v.on, off: Object.keys(v.off || {}).map(Number) }])) });
  assert.equal(st.get().altar.season, 2);
  assert.equal(st.get().altar.on, true);
  assert.deepEqual(st.buildCfg({ mode: 'run' }).altar.floors[3].off, [433]);
});
