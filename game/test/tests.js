// Pure-logic tests for the engine. No DOM, no timing: everything here is a
// function of data and a date, which is exactly why the 2027 switch can be
// proved by moving a clock instead of waiting for a year.

import * as rules from '../js/rules.js';
import { nearestIndex, middleIndex } from '../js/belt.js';
import * as score from '../js/score.js';
import * as explain from '../js/explain.js';
import * as progress from '../js/progress.js';
import * as finale from '../js/finale.js';
import { createI18n, preferredLanguage } from '../js/i18n.js';
import { bareUrl, payload, share, shownAddress } from '../js/share.js';
import { rankKey } from '../js/card.js';

const results = [];
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const pending = [];
function test(name, fn) {
  const slot = { name, ok: true };
  results.push(slot);
  const fail = e => { slot.ok = false; slot.why = e.message; };
  try {
    const out = fn();
    if (out && typeof out.then === 'function') pending.push(out.catch(fail));
  } catch (e) { fail(e); }
}
function assert(cond, msg) { if (!cond) throw new Error(msg || 'expected true'); }
function same(got, want, msg) {
  if (!eq(got, want)) throw new Error((msg || '') + ' got ' + JSON.stringify(got) +
    ', expected ' + JSON.stringify(want));
}

const d = s => new Date(s + 'T12:00:00Z');
const PLACES = [
  { id: 'home', tier: 1, labels: { de: 'Zuhause', en: 'Home' }, containers: [
    { id: 'restmuell', labels: { de: 'Restmüll', en: 'Residual' } },
    { id: 'papier', labels: { de: 'Papier', en: 'Paper' } },
    { id: 'gelbe_tonne', from: '2027-01-01', labels: { de: 'Gelbe Tonne', en: 'Yellow bin' } }
  ] },
  { id: 'insel', tier: 2, labels: { de: 'Insel', en: 'Island' }, containers: [
    { id: 'glas_weiss', labels: { de: 'Weißglas', en: 'Clear glass' } },
    { id: 'kunststoff', until: '2027-01-01', labels: { de: 'Kunststoff', en: 'Plastic' } },
    { id: 'metall', until: '2027-01-01', labels: { de: 'Metalle', en: 'Metals' } }
  ] }
];

test('until is exclusive, from is inclusive', () => {
  assert(rules.inWindow({ until: '2027-01-01' }, d('2026-12-31')), 'the eve is still inside');
  assert(!rules.inWindow({ until: '2027-01-01' }, d('2027-01-01')), 'on the day itself no longer');
  assert(rules.inWindow({ from: '2027-01-01' }, d('2027-01-01')), 'on the day itself already yes');
  assert(!rules.inWindow({ from: '2027-01-01' }, d('2026-12-31')), 'the day before not yet');
  assert(rules.inWindow({}, d('2026-08-27')), 'without a window — always');
});

test('the yellow bin is absent in 2026 and present in 2027', () => {
  const before = rules.stripOn(PLACES, d('2026-08-27')).map(c => c.id);
  const after = rules.stripOn(PLACES, d('2027-01-15')).map(c => c.id);
  assert(!before.includes('gelbe_tonne'), 'there must be no yellow bin in 2026');
  assert(after.includes('gelbe_tonne'), 'in 2027 it must appear');
});

test('the next change is the day the belt changes, and none after it', () => {
  same(rules.nextChange(PLACES, d('2026-12-13')), new Date('2027-01-01T00:00:00Z'));
  same(rules.nextChange(PLACES, d('2026-12-31')), new Date('2027-01-01T00:00:00Z'), 'the eve still looks ahead');
  same(rules.nextChange(PLACES, d('2027-01-01')), null, 'on the day itself there is nothing left to practise');
  // Playing by that day's rules: the strip a player trains on before the switch
  // is exactly the strip of the switch day.
  const ahead = rules.nextChange(PLACES, d('2026-12-13'));
  same(rules.stripOn(PLACES, ahead).map(c => c.id), rules.stripOn(PLACES, d('2027-01-15')).map(c => c.id));
});

test('packaging moves home with the yellow bin; traps keep their tier', () => {
  const pot = { id: 'becher', tier: 2, variants: [{ id: 'v', kind: 'composite', parts: [
    { id: 'b', destinations: [{ id: 'kunststoff', until: '2027-01-01' }, { id: 'gelbe_tonne', from: '2027-01-01' }] },
    { id: 'd', destinations: [{ id: 'metall', until: '2027-01-01' }, { id: 'gelbe_tonne', from: '2027-01-01' }] }] }] };
  const shards = { id: 'scherben', tier: 2, variants: [{ id: 'v', destinations: ['restmuell'] }] };
  same(rules.tierOn(pot, PLACES, d('2026-12-13')), 2, 'before the change the pot is an island object');
  same(rules.tierOn(pot, PLACES, d('2027-01-01')), 1, 'from the change a home object');
  same(rules.tierOn(shards, PLACES, d('2027-01-01')), 2, 'an undated trap stays where it was authored');
  const shelf = rules.itemsOn([pot, shards], PLACES, d('2027-01-01'));
  same(rules.itemsForTier(shelf, 1).map(i => i.id), ['becher']);
  same(pot.tier, 2, 'the data itself is not changed');
});

test('both packaging containers leave the island, glass stays', () => {
  const after = rules.stripOn(PLACES, d('2027-01-15')).map(c => c.id);
  assert(!after.includes('kunststoff'), 'plastic leaves');
  assert(!after.includes('metall'), 'metal leaves');
  assert(after.includes('glas_weiss'), 'glass stays');
});

test('a place with no containers left disappears from the strip', () => {
  const onlyPackaging = [{ id: 'x', tier: 1, labels: { de: 'X', en: 'X' },
    containers: [{ id: 'k', until: '2027-01-01', labels: { de: 'K', en: 'K' } }] }];
  same(rules.stripOn(onlyPackaging, d('2027-01-15')).length, 0);
});

test('the strip carries place order and index', () => {
  const strip = rules.stripOn(PLACES, d('2026-08-27'));
  same(strip.map(c => c.placeId), ['home', 'home', 'insel', 'insel', 'insel']);
  same(strip.map(c => c.placeIndex), [0, 0, 1, 1, 1]);
});

test('a tier only shows places already unlocked', () => {
  same(rules.stripForTier(PLACES, d('2026-08-27'), 1).map(c => c.id), ['restmuell', 'papier']);
  same(rules.stripForTier(PLACES, d('2026-08-27'), 2).map(c => c.id).length, 5);
});

test('destinations accept both the short and the dated form', () => {
  const holder = { destinations: ['papier', { id: 'kunststoff', until: '2027-01-01' },
                                  { id: 'gelbe_tonne', from: '2027-01-01' }] };
  same(rules.destinationsOn(holder, d('2026-08-27')), ['papier', 'kunststoff']);
  same(rules.destinationsOn(holder, d('2027-01-15')), ['papier', 'gelbe_tonne']);
});

test('a composite variant answers in parts', () => {
  const variant = { kind: 'composite', parts: [
    { id: 'karton', labels: {}, destinations: ['papier'] },
    { id: 'reste', labels: {}, destinations: ['bio'] }
  ] };
  const slots = rules.answerSlots(variant, d('2026-08-27'));
  same(slots.length, 2);
  same(slots.map(s => s.destinations), [['papier'], ['bio']]);
});

test('a borderline item falls slower than a plain one', () => {
  const strip = rules.stripForTier(PLACES, d('2026-08-27'), 1);
  const plain = rules.fallDuration({ tier: 1, attrs: [] }, ['papier'], strip, 'home');
  const slow = rules.fallDuration({ tier: 1, attrs: ['borderline'] }, ['papier'], strip, 'home');
  assert(slow > plain, 'a marked object must fall longer: ' + slow + ' vs ' + plain);
});

test('an item whose place is not the active one falls slower', () => {
  const strip = rules.stripForTier(PLACES, d('2026-08-27'), 2);
  const here = rules.fallDuration({ tier: 2, attrs: [] }, ['glas_weiss'], strip, 'insel');
  const away = rules.fallDuration({ tier: 2, attrs: [] }, ['glas_weiss'], strip, 'home');
  assert(away > here, 'changing place costs time: ' + away + ' vs ' + here);
});

test('a part falls by its own destination, not the whole item\'s', () => {
  const strip = rules.stripForTier(PLACES, d('2026-08-27'), 2);
  const homePart = rules.fallDuration({ tier: 2, attrs: [] }, ['papier'], strip, 'home');
  const awayPart = rules.fallDuration({ tier: 2, attrs: [] }, ['glas_weiss'], strip, 'home');
  assert(awayPart > homePart, 'a part that belongs in another place falls longer');
});

test('examination changes what can be read, not what is true', () => {
  const item = { id: 'dose', attrs: ['examine'], labels: { de: 'Aludose', en: 'Can' } };
  const variant = { id: 'pfand', kind: 'simple', labels: { de: 'mit Pfand', en: 'deposit' },
                    destinations: ['papier'] };
  const before = rules.visibleLabel(item, variant, false);
  const after = rules.visibleLabel(item, variant, true);
  assert(!before.legible, 'before a closer look the label is unreadable');
  assert(after.legible, 'after a closer look it is readable');
  same(before.detail, after.detail, 'the text is the same — only readability changes');
  same(after.name, 'Aludose');
});

test('an item without the examine attribute is legible from the start', () => {
  const shown = rules.visibleLabel({ id: 'x', attrs: [], labels: { de: 'X' } },
                                   { labels: { de: 'y' } }, false);
  assert(shown.legible);
});

test('a composite variant must be taken apart, a simple one must not', () => {
  assert(rules.variantNeedsSplit({ kind: 'composite', parts: [] }));
  assert(!rules.variantNeedsSplit({ kind: 'simple', destinations: ['papier'] }));
});

test('a tap never throws the object away', () => {
  const simple = { kind: 'simple', destinations: ['papier'] };
  const composite = { kind: 'composite', parts: [] };
  same(rules.tapAction(null), 'none');
  same(rules.tapAction({ examined: true, split: false, variant: simple }), 'none',
       'a plain object has nothing to answer a tap with');
  same(rules.tapAction({ examined: false, split: false, variant: simple }), 'examine');
  same(rules.tapAction({ examined: true, split: false, variant: composite }), 'split');
  same(rules.tapAction({ examined: true, split: true, variant: composite }), 'none',
       'an object taken apart does not come apart again');
});

test('parts are scored by slot, so the order they are sorted in does not matter', () => {
  const slots = [
    { id: 'karton', destinations: ['papier'] },
    { id: 'reste', destinations: ['bio'] }
  ];
  const inOrder = rules.scoreSlots(slots, { karton: 'papier', reste: 'bio' }, d('2026-08-27'));
  const reversed = rules.scoreSlots(slots, { reste: 'bio', karton: 'papier' }, d('2026-08-27'));
  same(inOrder.right, 2);
  same(reversed.right, inOrder.right, 'the order of parts does not affect the score');
});

test('a correct part still counts when another part is wrong', () => {
  const slots = [
    { id: 'huelle', destinations: ['papier'] },
    { id: 'becher', destinations: ['kunststoff'] }
  ];
  const score = rules.scoreSlots(slots, { huelle: 'papier', becher: 'restmuell' }, d('2026-08-27'));
  same(score.right, 1);
  same(score.detail.map(x => x.ok), [true, false]);
});

test('a wrong container in the right place is not a place error', () => {
  const strip = rules.stripOn(PLACES, d('2026-08-27'));
  same(rules.errorKind(strip, 'restmuell', ['papier']), 'container');
  same(rules.errorKind(strip, 'restmuell', ['glas_weiss']), 'place');
});

test('the aim frame picks the nearest container, not the one before it', () => {
  const centres = [50, 150, 250];
  same(nearestIndex(centres, 40), 0);
  same(nearestIndex(centres, 99), 0);
  same(nearestIndex(centres, 101), 1);
  same(nearestIndex(centres, 9999), 2);
});

test('shuffle keeps every item exactly once', () => {
  const list = [1, 2, 3, 4, 5, 6, 7, 8];
  same(rules.shuffle(list).sort((a, b) => a - b), list);
  same(list, [1, 2, 3, 4, 5, 6, 7, 8], 'the original list must not change');
});

test('dropping early is worth more, and being wrong early costs more', () => {
  const rightNow = score.scoreAnswer({ ok: true, early: true, remaining: 1 });
  const rightLate = score.scoreAnswer({ ok: true, early: false, remaining: 0 });
  const wrongNow = score.scoreAnswer({ ok: false, early: true, remaining: 1 });
  const wrongLate = score.scoreAnswer({ ok: false, early: false, remaining: 0 });
  same([rightNow, rightLate, wrongNow, wrongLate], [150, 100, -75, -50]);
  assert(rightNow > rightLate, 'an early right answer is worth more');
  assert(wrongNow < wrongLate, 'an early mistake costs more');
});

test('the early bonus shrinks as the object falls', () => {
  const top = score.scoreAnswer({ ok: true, early: true, remaining: 1 });
  const middle = score.scoreAnswer({ ok: true, early: true, remaining: 0.5 });
  const bottom = score.scoreAnswer({ ok: true, early: true, remaining: 0 });
  assert(top > middle && middle > bottom, [top, middle, bottom].join(' > '));
  same(bottom, 100, 'right at the belt an early drop adds nothing any more');
});

test('taking an item apart never scores below sending it whole', () => {
  const bothWrong = score.scoreAnswer({ ok: false, early: false, remaining: 0 }) * 2;
  same(bothWrong, -100, 'without a floor two mistakes would cost double');
  same(score.splitFloor(bothWrong, score.POINTS.wrong), -50, 'the floor per R9');
  same(score.splitFloor(200, score.POINTS.wrong), 200, 'a good split is not touched by the floor');
});

test('a tier clears on a share, not on a clean run', () => {
  assert(score.tierCleared(7, 10), '70% passes');
  assert(!score.tierCleared(69, 100), '69% does not pass');
  assert(score.tierCleared(10, 10), 'a clean run passes too');
  assert(!score.tierCleared(0, 0), 'without answers there is nothing to count');
});

test('a correct answer still names the other correct destinations', () => {
  const strip = rules.stripOn(PLACES, d('2026-08-27'));
  const line = explain.explainSlot({
    strip,
    slot: { id: 'whole', labels: { de: 'Ladegerät' }, destinations: ['restmuell', 'papier'] },
    chosen: 'restmuell', errorKind: 'container'
  });
  assert(line.ok, 'the answer is right');
  same(line.also, ['Papier'], 'the second right destination is named even after a right answer');
});

test('a place error is explained as a place, not as a container', () => {
  const strip = rules.stripOn(PLACES, d('2026-08-27'));
  const line = explain.explainSlot({
    strip, slot: { id: 'whole', labels: { de: 'Flasche' }, destinations: ['glas_weiss'] },
    chosen: 'restmuell', errorKind: 'place'
  });
  assert(!line.ok);
  same(line.kind, 'place');
  same([line.chosenPlace, line.wantedPlace], ['Zuhause', 'Insel']);
});

test('three reasons answer three different questions, in order', () => {
  const item = { id: 'karton', explanation: { de: 'zwei Antworten, nicht eine' } };
  const variant = { id: 'fettig', kind: 'composite', labels: { de: 'mit Resten' },
                    explanation: { de: 'mit Resten ist er nicht mehr sauber' } };
  const slots = [{ id: 'reste', labels: { de: 'Reste' },
                   explanation: { de: 'Essensreste gehören in die Biotonne' } }];
  const got = explain.reasons({ item, variant, slots, lang: 'de' });
  same(got.map(r => r.text), [
    'Essensreste gehören in die Biotonne',
    'mit Resten ist er nicht mehr sauber',
    'zwei Antworten, nicht eine'
  ], 'first the part, then the variant, then the object');
});

test('a simple variant explains itself once, not twice', () => {
  const item = { id: 'dose', explanation: { de: 'das DPG-Logo entscheidet' } };
  const variant = { id: 'frei', kind: 'simple', labels: { de: 'Pfandfrei' },
                    explanation: { de: 'ohne Pfandzeichen: Metall' } };
  // A simple variant's slot is the variant itself, and they share one explanation.
  const slots = [{ id: 'frei', labels: { de: 'Pfandfrei' },
                   explanation: variant.explanation }];
  const got = explain.reasons({ item, variant, slots, lang: 'de' });
  same(got.map(r => r.text), ['ohne Pfandzeichen: Metall', 'das DPG-Logo entscheidet']);
  same(got[0].scope, null, 'a single slot needs no heading — it is already in the answer line');
});

test('an item with one reason still explains itself', () => {
  const item = { id: 'x', explanation: { de: 'nur eins' } };
  const got = explain.reasons({ item, variant: { id: 'v' }, slots: [{ id: 'v' }], lang: 'de' });
  same(got.map(r => r.text), ['nur eins']);
  same(got[0].scope, null, 'the general explanation comes without a heading');
});

test('the same sentence is never shown twice', () => {
  const text = { de: 'one and the same' };
  const got = explain.reasons({ item: { explanation: text },
                                variant: { explanation: text }, slots: [], lang: 'de' });
  same(got.length, 1);
});

test('a missing translation falls back rather than showing nothing', () => {
  same(explain.reasonText({ explanation: { en: 'only english' } }, 'de'), 'only english');
  same(explain.reasonText({}, 'de'), '');
});

// --- U6, the ladder ---------------------------------------------------------
// A ladder of four rungs whose third has no items: half-authored content is the
// normal state of this project for months, and the ladder has to stay walkable
// through it.
const LADDER = {
  places: [
    { id: 'home', tier: 1, labels: { de: 'Zuhause', en: 'Home' }, containers: [
      { id: 'restmuell', labels: { de: 'Restmüll', en: 'Residual' } },
      { id: 'papier', labels: { de: 'Papier', en: 'Paper' } } ] },
    { id: 'shop', tier: 2, labels: { de: 'Im Laden', en: 'At the shop' }, containers: [
      { id: 'pfandautomat', labels: { de: 'Pfandautomat', en: 'Deposit machine' } },
      { id: 'batteriebox', labels: { de: 'Batteriebox', en: 'Battery box' } },
      { id: 'elektro_ruecknahme', labels: { de: 'Rücknahme Elektro', en: 'Take-back' } } ] },
    { id: 'insel', tier: 3, labels: { de: 'Insel', en: 'Island' }, containers: [
      { id: 'glas_weiss', labels: { de: 'Weißglas', en: 'Clear glass' } } ] },
    { id: 'hof', tier: 4, labels: { de: 'Wertstoffhof', en: 'Recycling centre' }, containers: [
      { id: 'sperrmuell', labels: { de: 'Sperrmüll', en: 'Bulky waste' } } ] }
  ],
  items: [{ id: 'a', tier: 1 }, { id: 'b', tier: 2 }, { id: 'd', tier: 4 }]
};
const NOW = d('2026-08-27');
const places = n => new Set(rules.stripForTier(LADDER.places, NOW, n).map(c => c.placeId)).size;

test('the tab row has nothing to show until a second place opens', () => {
  same(places(1), 1, 'at the first tier there is one place — nothing to switch between');
  same(places(2), 2, 'at the second there are two, and the row of tabs appears');
});

test('the shop opens as one place with three containers', () => {
  const opened = progress.placesOpened(LADDER.places, NOW, 1, 2);
  same(opened.map(p => p.id), ['shop']);
  same(opened[0].containers.map(c => c.id),
       ['pfandautomat', 'batteriebox', 'elektro_ruecknahme']);
});

test('a place unlocked earlier is still on the belt later', () => {
  const strip = rules.stripForTier(LADDER.places, NOW, 4).map(c => c.id);
  assert(strip.includes('restmuell'), 'the bin in the flat does not go anywhere');
  assert(strip.includes('pfandautomat'), 'the machine in the shop stays too');
});

test('a tier with no verified items is not on the ladder', () => {
  same(progress.ladder(LADDER, NOW), [1, 2, 4]);
  assert(!progress.isPlayable(LADDER, NOW, 3), 'the third tier has a place but no objects');
});

test('clearing a tier advances, and the skipped tier is named', () => {
  const out = progress.outcome({ content: LADDER, date: NOW, tier: 2, right: 7, answered: 10 });
  same(out.kind, 'advance');
  same(out.tier, 4);
  same(out.skipped, [3], 'a skipped rung is explained, not passed over in silence');
  same(out.opened.map(p => p.id), ['insel', 'hof'], 'both places open, including the skipped one');
});

test('failing a tier repeats it and never blocks the ladder', () => {
  const out = progress.outcome({ content: LADDER, date: NOW, tier: 1, right: 6, answered: 10 });
  same(out.kind, 'retry');
  same(out.tier, 1);
});

test('the last playable tier ends in the finale, not in a sixth tier', () => {
  const out = progress.outcome({ content: LADDER, date: NOW, tier: 4, right: 10, answered: 10 });
  same(out.kind, 'finale');
});

test('a retried tier replaces its earlier attempt in the run total', () => {
  let run = progress.createRun(1);
  run = progress.recordTier(run, { tier: 1, right: 3, answered: 10, points: -100 });
  run = progress.recordTier(run, { tier: 1, right: 9, answered: 10, points: 900 });
  run = progress.recordTier(run, { tier: 2, right: 5, answered: 5, points: 500 });
  same(run.points, 1400, 'a failed attempt does not drag the run down a second time');
  same(progress.runTotals(run), { right: 14, answered: 15, points: 1400 });
});

test('a fresh run starts at the first tier and remembers nothing', () => {
  same(progress.createRun().startedAt, 1);
  same(progress.createRun().tiers, [], 'nothing is carried over from the previous run');
  // The R contract under test: a full run leaves nothing on the device. Checked
  // here is what can be checked without the DOM: these functions themselves write nothing.
  let stored = null;
  try { stored = localStorage.length + sessionStorage.length; } catch (e) { stored = 0; }
  progress.recordTier(progress.createRun(), { tier: 1, right: 1, answered: 1, points: 100 });
  let after = null;
  try { after = localStorage.length + sessionStorage.length; } catch (e) { after = 0; }
  same(after, stored, 'the ladder writes to neither localStorage nor sessionStorage');
  same(document.cookie, '', 'and sets no cookies');
});

test('tier order comes from the data, not from a constant', () => {
  const reordered = LADDER.places.map(p => ({ ...p, tier: 5 - p.tier }));
  same(progress.tierOrder(reordered, NOW), [1, 2, 3, 4]);
  same(progress.placesOpened(reordered, NOW, 0, 1).map(p => p.id), ['hof']);
});

// --- languages (U8) ---------------------------------------------------------
const BUNDLE = { de: { _language: 'Deutsch', hi: 'Hallo {name}', only: 'nur deutsch' },
                 en: { _language: 'English', hi: 'Hello {name}' },
                 fr: { _language: 'Français', hi: 'Salut {name}', only: 'seulement' } };

test('a third language is selectable with no code naming it', () => {
  const i = createI18n(BUNDLE, 'fr');
  same(i.langs, ['de', 'en', 'fr']);
  same(i.t('hi', { name: 'Anna' }), 'Salut Anna');
  same(i.name('fr'), 'Français');
});

test('the browser language decides, an explicit choice wins', () => {
  same(preferredLanguage(null, ['en-GB', 'de'], ['de', 'en']), 'en');
  same(preferredLanguage('de', ['en-GB'], ['de', 'en']), 'de');
  same(preferredLanguage(null, ['pt-BR'], ['de', 'en']), 'de', 'an unknown language falls back to German');
});

test('a missing string falls back to German, rule content to any language', () => {
  const i = createI18n(BUNDLE, 'en');
  same(i.t('only'), 'nur deutsch');
  same(i.pick({ de: 'Glas' }), 'Glas');
  same(i.pick({ en: 'Glass' }), 'Glass');
  same(i.pick(null), '');
});

test('container names follow the language of the explanation', () => {
  const strip = rules.stripOn(PLACES, d('2026-08-27'));
  const line = explain.explainSlot({ strip, slot: { id: 's', labels: { de: 'Flasche', en: 'Bottle' },
    destinations: ['glas_weiss'] }, chosen: 'glas_weiss', errorKind: 'container', lang: 'en' });
  same([line.part, line.chosen], ['Bottle', 'Clear glass']);
});

test('a destination not yet on the belt is not named as the answer', () => {
  const strip = rules.stripForTier(PLACES, d('2026-08-27'), 1);
  const line = explain.explainSlot({ strip, slot: { id: 's', labels: { de: 'Akku' },
    destinations: ['glas_weiss', 'papier'] }, chosen: 'restmuell', errorKind: 'container' });
  same(line.wanted, ['Papier']);
});

// --- the tree (U7) -----------------------------------------------------------
const TREE = {
  decorations: [{ id: 'kugel' }, { id: 'netz' }],
  routes: [
    { id: 'hof', year_round: true },
    { id: 'sammel', windows: [{ from: '2026-01-07', until: '2026-02-05' }] },
    { id: 'strasse', illegal: true }
  ]
};

test('a stripped tree to the recycling centre is right on any date', () => {
  same(finale.judge(TREE, 'hof', d('2026-01-08')).kind, 'ok');
  same(finale.judge(TREE, 'hof', d('2026-07-15')).kind, 'ok');
});

test('a collection point is right inside its window and closed outside it', () => {
  const inside = finale.judge(TREE, 'sammel', d('2026-02-04'));
  same(inside.kind, 'ok');
  same(inside.also.map(r => r.id), ['hof'], 'other open routes are named after a right answer too');
  same(finale.judge(TREE, 'sammel', d('2026-02-05')).kind, 'closed', 'until is exclusive');
});

test('only a place outside every route is illegal dumping', () => {
  const v = finale.judge(TREE, 'strasse', d('2026-01-08'));
  same(v.kind, 'illegal');
  assert(v.points < finale.judge(TREE, 'sammel', d('2026-07-01')).points, 'dumping costs more than a closed route');
});

test('an unstripped tree cannot be routed', () => {
  assert(!finale.stripped(TREE, new Set(['kugel'])), 'the net is still on the tree');
  assert(finale.stripped(TREE, new Set(['kugel', 'netz'])));
});

test('opening days are spoken inclusively', () => {
  const fmt = x => x.toISOString().slice(5, 10);
  same(finale.windowText(TREE.routes[1], fmt), '01-07 – 02-04');
});

// --- sharing (U11) -----------------------------------------------------------
test('a shared link carries no source tag and no identifier', () => {
  same(bareUrl('https://muell.sergei-grieg.de/?src=reddit-munich&lang=en'), 'https://muell.sergei-grieg.de/');
  same(bareUrl('https://muell.sergei-grieg.de/index.html?x=1#y'), 'https://muell.sergei-grieg.de/');
  const p = payload({ text: '1200 Punkte', href: 'https://muell.sergei-grieg.de/?src=toytown' });
  same(p, { text: '1200 Punkte', url: 'https://muell.sergei-grieg.de/' });
});

test('the picture names the address with its path', () => {
  same(shownAddress('https://sergei-grieg.de/muell/'), 'sergei-grieg.de/muell');
  same(shownAddress('https://muell.sergei-grieg.de/'), 'muell.sergei-grieg.de');
});

test('without a share sheet the result goes to the clipboard', async () => {
  let copied = null;
  const nav = { clipboard: { writeText: async s => { copied = s; } } };
  same(await share({ text: 'a', url: 'b' }, nav), 'copied');
  same(copied, 'a b');
});

test('the picture goes with the words where the share sheet takes a file', async () => {
  let sent = null;
  const files = ['card.png'];
  const nav = { canShare: d => !!d.files, share: async d => { sent = d; } };
  same(await share({ text: 'a', url: 'b', files }, nav), 'image');
  same(sent, { files, text: 'a', url: 'b' });
});

test('a share sheet that takes no file still gets the words', async () => {
  let sent = null;
  const nav = { canShare: d => !d.files, share: async d => { sent = d; } };
  same(await share({ text: 'a', url: 'b', files: ['card.png'] }, nav), 'shared');
  same(sent, { text: 'a', url: 'b' });
});

test('a card ranks the share of right answers, not the points', () => {
  same(rankKey(9, 10), 'card_rank_top');
  same(rankKey(7, 10), 'card_rank_mid');
  same(rankKey(6, 10), 'card_rank_low');
  same(rankKey(0, 0), 'card_rank_low');
});

test('the first tier plays ten of its own objects', () => {
  const items = Array.from({ length: 14 }, (_, i) => ({ id: 'a' + i, tier: 1 }));
  const round = rules.roundFor(items, 1);
  same(round.length, 10);
  same(new Set(round.map(i => i.id)).size, 10, 'no repeats');
});

const SHELF = [...Array.from({ length: 30 }, (_, i) => ({ id: 'h' + i, tier: 1 })),
               ...Array.from({ length: 20 }, (_, i) => ({ id: 's' + i, tier: 2 }))];

test('a later tier is twice as long: its own objects first, then a mix', () => {
  const round = rules.roundFor(SHELF, 2);
  same(round.length, 24);
  assert(round.slice(0, 6).every(i => i.tier === 2), 'the first six are from the new place');
  const tail = round.slice(6);
  same(tail.filter(i => i.tier === 1).length, 10, 'the mix holds ten objects from earlier levels');
  same(tail.filter(i => i.tier === 2).length, 8);
  same(new Set(round.map(i => i.id)).size, 24, 'no repeats within a round');
});

test('objects already met in this run come last', () => {
  const seen = new Set(Array.from({ length: 20 }, (_, i) => 'h' + i));
  const round = rules.roundFor(SHELF, 2, seen);
  const earlier = round.filter(i => i.tier === 1);
  assert(earlier.every(i => !seen.has(i.id)), 'unseen ones are taken from the previous level');
});

test('the game opens with three objects that need neither taking apart nor a closer look', () => {
  const box = id => ({ id, tier: 1, variants: [{ kind: 'composite', parts: [] }] });
  const look = id => ({ id, tier: 1, attrs: ['examine'], variants: [{ kind: 'simple' }, { kind: 'simple' }] });
  const plain = id => ({ id, tier: 1, variants: [{ kind: 'simple' }] });
  const shelf = [box('k1'), box('k2'), box('k3'), box('k4'), look('e1'), look('e2'), look('e3'),
                 plain('p1'), plain('p2'), plain('p3')];
  for (let run = 0; run < 20; run++) {
    const round = rules.roundFor(shelf, 1);
    assert(round.slice(0, 3).every(rules.isPlain), 'the first three need neither taking apart nor a closer look');
    same(round.length, 10);
  }
});

test('a place opens on its middle container, not its first', () => {
  const strip = [0, 0, 0, 1, 1, 1, 1, 1, 1, 2, 2].map(placeIndex => ({ placeIndex }));
  same(middleIndex(strip, 0), 1, 'of three, the second');
  same(middleIndex(strip, 1), 5, 'of six, the left of the two middle ones');
  same(middleIndex(strip, 2), 9, 'of two, the left one');
  same(middleIndex(strip, 7), -1);
});

test('a thin tier borrows from earlier ones instead of playing short', () => {
  const thin = SHELF.filter(i => i.tier === 1 || i.id === 's0' || i.id === 's1');
  const round = rules.roundFor(thin, 2);
  same(round.length, 24);
  same(round.slice(0, 2).map(i => i.tier), [2, 2]);
});await Promise.all(pending);
const box = document.getElementById('out');
const bad = results.filter(r => !r.ok);
box.innerHTML = results.map(r =>
  '<div class="' + (r.ok ? 'ok' : 'bad') + '">' + (r.ok ? '✓' : '✗') + ' ' + r.name +
  (r.ok ? '' : '<br><small>' + r.why + '</small>') + '</div>').join('');
document.getElementById('sum').textContent =
  results.length + ' tests, failed ' + bad.length;
document.title = (bad.length ? '✗ ' : '✓ ') + document.title;
window.__results = { total: results.length, failed: bad.length, bad };
