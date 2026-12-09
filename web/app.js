'use strict';

(() => {
  const POPULATION = 5000;
  const DEFAULT_SEED = 20261203;
  const CALIBRATION_SEEDS = [20250601, 20250602, 20250603];
  // Existing offline calibration output, reused for every browser run.
  const BROWSER_WEIGHTS = { publication: 0.9405920862144698, comment: 1.0506758821620372 };
  const REFERENCE = {
    source: '新华网报道 · 2025 微博 V 影响力大会',
    url: 'https://www3.xinhuanet.com/tech/20251018/2a5ba3e3daf54dc6975e86d8587e8730/c.html',
    daily_active_users: 261_000_000,
    published_posts: 105_000_000,
    comments: 63_000_000,
    likes: 197_000_000
  };
  const TOPICS = ['娱乐影视', '生活经验', '体育赛事', '游戏动漫', '科技数码', '美食旅行', '社会资讯', '教育职场'];
  const GROUPS = [
    { name: '以浏览为主', count: 3250, dailyActive: 0.55, sessions: 1, open: 0.40, original: 0, repost: 0, comment: 0 },
    { name: '偶尔互动', count: 1500, dailyActive: 0.78, sessions: 2, open: 0.55, original: 0.25, repost: 0.035, comment: 0.085 },
    { name: '高频发博', count: 250, dailyActive: 0.96, sessions: 4, open: 0.65, original: 0.45, repost: 0.065, comment: 0.15 }
  ];
  const HOUR_WEIGHTS = [4,3,2,2,2,3,5,7,9,10,10,10,10,9,9,9,10,11,12,13,14,14,12,8];
  const HOUR_TOTAL = HOUR_WEIGHTS.reduce((total, weight) => total + weight, 0);

  function randomGenerator(seed) {
    let state = seed >>> 0;
    return () => {
      state = (state + 0x6D2B79F5) >>> 0;
      let mixed = Math.imul(state ^ (state >>> 15), state | 1);
      mixed ^= mixed + Math.imul(mixed ^ (mixed >>> 7), mixed | 61);
      return ((mixed ^ (mixed >>> 14)) >>> 0) / 0x100000000;
    };
  }

  function sessionHour(random) {
    let draw = random() * HOUR_TOTAL;
    return HOUR_WEIGHTS.findIndex(weight => (draw -= weight) < 0);
  }

  function counts() {
    return { original_posts: 0, reposts: 0, published_posts: 0, comments: 0, impressions: 0, opens: 0, sessions: 0 };
  }

  function simulateDay(weights, random, scheduleRandom) {
    const dayTopics = TOPICS.map(() => []);
    const topicPosts = TOPICS.map(() => 0);
    const next = values => values[Math.floor(random() * values.length)];
    let postId = 0;
    const agents = [];
    const groupCounts = GROUPS.map(group => ({ name: group.name, population: group.count, active_users: 0, ...counts() }));
    GROUPS.forEach((group, groupIndex) => {
      for (let i = 0; i < group.count; i++) {
        agents.push({ group, groupIndex, id: agents.length, interest: Math.floor(random() * TOPICS.length) });
      }
    });

    let daily;
    // A warm-up day supplies posts still eligible at the start of the measured day.
    for (const day of [-1, 0]) {
      daily = { active_users: 0, ...counts(), hours: [] };
      const schedule = HOUR_WEIGHTS.map(() => []);
      const shown = new Map();
      for (const agent of agents) {
        if (scheduleRandom() >= agent.group.dailyActive) continue;
        daily.active_users++;
        if (day === 0) groupCounts[agent.groupIndex].active_users++;
        for (let session = 0; session < agent.group.sessions; session++) schedule[sessionHour(scheduleRandom)].push(agent);
      }

      for (const [hour, sessions] of schedule.entries()) {
        const time = day * 24 + hour;
        const slot = { hour, online_users: new Set(sessions.map(agent => agent.id)).size, ...counts() };
        const pending = [];
        const publish = (agent, topic, action) => {
          slot[action]++;
          pending.push({ id: postId++, author: agent.id, topic, time });
          if (day === 0) {
            const stratum = groupCounts[agent.groupIndex];
            stratum[action]++;
            stratum.published_posts++;
            topicPosts[topic]++;
          }
        };
        for (const posts of dayTopics) {
          while (posts.length && posts[0].time < time - 6) posts.shift();
        }
        const available = dayTopics.flat();

        for (const agent of sessions) {
          const { group } = agent;
          const stratum = day === 0 ? groupCounts[agent.groupIndex] : null;
          slot.sessions++;
          if (stratum) stratum.sessions++;
          if (random() < Math.min(1, group.original * weights.publication)) {
            publish(agent, agent.interest, 'original_posts');
          }
          let seen = shown.get(agent.id);
          if (!seen) shown.set(agent.id, seen = new Set());
          for (let position = 0; position < 4; position++) {
            const preferred = dayTopics[agent.interest];
            const pool = preferred.length && random() < 0.75 ? preferred : available;
            if (!pool.length) continue;
            const post = next(pool);
            if (post.author === agent.id || seen.has(post.id)) continue;
            seen.add(post.id);
            slot.impressions++;
            if (stratum) stratum.impressions++;
            if (random() >= group.open) continue;
            slot.opens++;
            if (stratum) stratum.opens++;
            if (random() < Math.min(1, group.comment * weights.comment)) {
              slot.comments++;
              if (stratum) stratum.comments++;
            }
            if (random() < Math.min(1, group.repost * weights.publication)) {
              publish(agent, post.topic, 'reposts');
            }
          }
        }

        for (const post of pending) dayTopics[post.topic].push(post);
        slot.published_posts = slot.original_posts + slot.reposts;
        for (const key of Object.keys(counts())) daily[key] += slot[key];
        daily.hours.push(slot);
      }
    }
    return { ...daily, groups: groupCounts, topics: TOPICS.map((topic, index) => ({ topic, published_posts: topicPosts[index] })) };
  }

  function simulateSeededDay(seed, weights) {
    return simulateDay(weights, randomGenerator(seed), randomGenerator(seed ^ 0x6A09E667));
  }

  let calibratedWeights;
  function calibrate() {
    if (calibratedWeights) return calibratedWeights;
    const weights = { publication: 1, comment: 1 };
    for (let iteration = 0; iteration < 3; iteration++) {
      const trials = CALIBRATION_SEEDS.map(seed => simulateSeededDay(seed, weights));
      const active = trials.reduce((total, sample) => total + sample.active_users, 0);
      const publications = trials.reduce((total, sample) => total + sample.published_posts, 0);
      const comments = trials.reduce((total, sample) => total + sample.comments, 0);
      weights.publication *= (active * REFERENCE.published_posts / REFERENCE.daily_active_users) / publications;
      weights.comment *= (active * REFERENCE.comments / REFERENCE.daily_active_users) / comments;
    }
    calibratedWeights = weights;
    return calibratedWeights;
  }

  function runSimulation() {
    return {
      population: POPULATION, simulated_hours: 24,
      simulation: simulateDay(BROWSER_WEIGHTS, Math.random, Math.random)
    };
  }

  function run(seed = DEFAULT_SEED) {
    if (!Number.isInteger(seed) || seed < 0 || seed > 0xFFFFFFFF) {
      throw new RangeError('随机种子范围为 0 至 4294967295。');
    }
    if (CALIBRATION_SEEDS.includes(seed)) throw new RangeError('此随机种子用于校准，请选择其他种子复跑。');
    const weights = calibrate();
    const calibrated = simulateSeededDay(seed, weights);
    const initial = simulateSeededDay(seed, { publication: 1, comment: 1 });
    const compare = key => {
      const simulated = calibrated[key];
      const actual = REFERENCE[key];
      const benchmark = actual / REFERENCE.daily_active_users * calibrated.active_users;
      return { initial: initial[key], calibrated: simulated, observed_daily: actual, benchmark,
        scaled_daily: simulated / calibrated.active_users * REFERENCE.daily_active_users,
        relative_error: simulated / benchmark - 1 };
    };
    return {
      kind: 'weibo_daily_activity_baseline_v1',
      seed, population: POPULATION, simulated_hours: 24,
      reference: { ...REFERENCE },
      calibration: { seeds: [...CALIBRATION_SEEDS], weights: { ...weights }, independently_validated: false },
      comparison: { published_posts: compare('published_posts'), comments: compare('comments') },
      initial, calibrated
    };
  }

  if (typeof module === 'undefined') {
    window.runWeiboDailySimulation = runSimulation;
  } else {
    module.exports = { run };
    if (require.main === module) {
      try {
        const seed = process.argv[2] === undefined ? DEFAULT_SEED : Number(process.argv[2]);
        process.stdout.write(JSON.stringify(run(seed), null, 2) + '\n');
      } catch (error) {
        process.stderr.write(error.message + '\n');
        process.exitCode = 1;
      }
    }
  }
})();
