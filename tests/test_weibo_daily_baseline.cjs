const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { test } = require('node:test');
const vm = require('node:vm');
const { run } = require('../web/app.js');

const METRICS = ['original_posts', 'reposts', 'published_posts', 'comments', 'impressions', 'opens', 'sessions'];
const sum = (rows, key) => rows.reduce((total, row) => total + row[key], 0);

test('the browser runs without a supplied or exported seed', () => {
  let draws = 0;
  const browserMath = Object.create(Math);
  browserMath.random = () => { draws++; return Math.random(); };
  const window = {};
  vm.runInNewContext(readFileSync(require.resolve('../web/app.js'), 'utf8'), { Math: browserMath, window });
  const { simulation, ...settings } = window.runWeiboDailySimulation();
  assert.equal(settings.population, 5000);
  assert.equal(settings.simulated_hours, 24);
  assert.ok(!Object.hasOwn(settings, 'seed'));
  assert.equal(simulation.hours.length, 24);
  assert.ok(draws > 5000);
});

test('the 24-hour benchmark conserves activity across hours, groups and topics', () => {
  const result = run();
  assert.equal(result.population, 5000);
  assert.equal(result.simulated_hours, 24);
  assert.equal(result.kind, 'weibo_daily_activity_baseline_v1');
  for (const day of [result.initial, result.calibrated]) {
    assert.ok(day.active_users > 0 && day.active_users <= result.population);
    assert.deepEqual(day.hours.map(row => row.hour), Array.from({ length: 24 }, (_, index) => index));
    assert.equal(sum(day.groups, 'population'), result.population);
    assert.equal(sum(day.groups, 'active_users'), day.active_users);
    assert.equal(day.published_posts, day.original_posts + day.reposts);
    assert.ok(day.topics.every(row => row.published_posts > 0));
    assert.equal(sum(day.topics, 'published_posts'), day.published_posts);
    for (const key of METRICS) {
      assert.equal(sum(day.hours, key), day[key], key);
      assert.equal(sum(day.groups, key), day[key], key);
    }
    for (const hour of day.hours) {
      assert.ok(hour.online_users <= hour.sessions);
      assert.ok(hour.opens <= hour.impressions);
      assert.ok(hour.comments <= hour.opens);
    }
  }
  assert.equal(result.initial.active_users, result.calibrated.active_users);
});

test('the comparison uses simulated daily active users and the historical reference from one source', () => {
  const { calibrated, comparison, reference, calibration } = run();
  assert.equal(reference.daily_active_users, 261_000_000);
  assert.equal(reference.published_posts, 105_000_000);
  assert.equal(reference.comments, 63_000_000);
  assert.equal(calibration.independently_validated, false);
  for (const key of ['published_posts', 'comments']) {
    const value = comparison[key];
    assert.equal(value.calibrated, calibrated[key]);
    assert.equal(value.observed_daily, reference[key]);
    assert.equal(value.benchmark, reference[key] / reference.daily_active_users * calibrated.active_users);
    assert.equal(value.scaled_daily, calibrated[key] / calibrated.active_users * reference.daily_active_users);
    assert.equal(value.relative_error, value.calibrated / value.benchmark - 1);
  }
  assert.deepEqual(run(), run(20261203));
  assert.notDeepEqual(run(20261204).calibrated.hours, calibrated.hours);
  for (const seed of calibration.seeds) assert.throws(() => run(seed), /校准/);
  for (const seed of [-1, 0.01, 2 ** 32]) assert.throws(() => run(seed), RangeError);
});
