// Browser regression with local fixtures for every API request, including model-backed jobs.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { readFile } = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');

const root = path.resolve(__dirname, '..');
const origin = 'http://simulation-ui.test';
const apiKey = 'sk-ui-fixture';
const { dataset, result } = JSON.parse(execFileSync('python3', ['-B', '-c', `
import json
import sys
sys.path.insert(0, 'tests')
from agent_model import run_agent_simulation
from contracts import validate_dataset, validate_simulation
from hotness_evaluation import build_hotness_evaluation
from test_agent_model import fixture, request

source = fixture()
source['platform'] = {'platform_id': 'weibo', 'name': '微博'}
dataset = validate_dataset(source)
body = request(dataset, steps=2)
body['time_parameters']['duration_minutes'] = 2
body['activity_parameters'] = {'mode': 'hawkes_circadian_v1'}
body['recommendation_parameters'] = {'mode': 'weibo_public_v1'}
result = run_agent_simulation(dataset, validate_simulation(body, dataset))
result['llm'] = {'calls': [], 'summary': {'call_count': 0}}
result['evaluation'] = build_hotness_evaluation(dataset, result)
print(json.dumps({'dataset': dataset, 'result': result}))
`], { cwd: root, encoding: 'utf8' }));

async function main() {
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const page = await browser.newPage();
    const jobs = new Map();
    const submissions = [];
    const errors = [];
    const files = new Map([
      ['/', ['index.html', 'text/html']],
      ['/xiaohongshu-composer.js', ['xiaohongshu-composer.js', 'text/javascript']],
      ['/xiaohongshu-composer.css', ['xiaohongshu-composer.css', 'text/css']],
    ]);
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', async route => {
      const request = route.request();
      const pathname = new URL(request.url()).pathname;
      const file = files.get(pathname);
      if (file) {
        const [name, contentType] = file;
        return route.fulfill({ contentType, body: await readFile(path.join(root, 'web', name)) });
      }
      if (pathname === '/api/v1/platforms') {
        return route.fulfill({ json: { items: [{
          platform_id: 'weibo', name: '微博', recommendation_mode: 'weibo_public_v1',
          datasets: [{ ...dataset, event_title: dataset.event.title, stats: { users: dataset.users.length } }],
        }] } });
      }
      if (pathname === '/api/v1/platforms/weibo/release-plans') {
        return route.fulfill({ json: { items: [] } });
      }
      if (pathname === '/api/v1/datasets' && request.method() === 'POST') {
        return route.fulfill({ status: 201, json: { dataset_id: dataset.dataset_id } });
      }
      if (pathname.endsWith('/datasets/' + dataset.dataset_id)) {
        return route.fulfill({ json: dataset });
      }
      if (pathname === '/api/v1/simulations') {
        if (request.method() === 'GET') return route.fulfill({ json: { items: [...jobs.values()] } });
        const body = request.postDataJSON();
        submissions.push({ key: await request.headerValue('X-Model-Api-Key'), body });
        const job_id = String(submissions.length).padStart(32, '0');
        jobs.set(job_id, {
          job_id, status: 'completed', request: body, scenario_name: body.scenario_name,
          platform_id: 'weibo', summary: result.summary, metadata: result.metadata,
        });
        return route.fulfill({ status: 202, json: { job_id, status: 'queued' } });
      }
      const [, id, resource] = pathname.match(/^\/api\/v1\/simulations\/([^/]+)(?:\/([^/]+))?$/) || [];
      if (jobs.has(id)) {
        if (!resource) return route.fulfill({ json: jobs.get(id) });
        if (resource === 'dataset') return route.fulfill({ json: dataset });
        if (resource === 'bundle') return route.fulfill({ json: { ...result, job_id: id, request: jobs.get(id).request } });
        if (result[resource]) return route.fulfill({ json: { job_id: id, ...result[resource] } });
      }
      return route.fulfill({ status: 404, json: { error: { message: 'Unexpected fixture request: ' + pathname } } });
    });

    await page.goto(origin);
    await page.locator('#loadPlatformDatasetBtn').click({ timeout: 5000 });
    await page.locator('#llmApiKeyInput').fill(apiKey);
    await page.evaluate(() => { window.sameSimulationPage = true; });
    const run = async number => {
      await page.locator('#runBtn').click({ timeout: 4000 });
      await page.waitForFunction(id => document.querySelector('#jobId').textContent === id &&
        document.querySelector('#runStatus').textContent.includes('仿真完成') &&
        document.querySelector('#simulationForm').getAttribute('aria-busy') === 'false',
      String(number).padStart(32, '0'), { timeout: 5000 }).catch(async error => {
        error.message += '\n' + await page.locator('#runStatus').textContent();
        throw error;
      });
    };
    await run(1);
    await run(2);
    assert.equal(await page.evaluate(() => window.sameSimulationPage), true);
    assert.deepEqual(submissions.map(({ key }) => key), [apiKey, apiKey]);
    assert.deepEqual(submissions[0].body, submissions[1].body);
    assert.ok(submissions.every(({ body }) => !JSON.stringify(body).includes(apiKey)));
    await page.reload();
    await page.waitForFunction(() => document.querySelector('#runStatus').textContent.includes('已载入历史完整结果'));
    assert.equal(await page.locator('#llmApiKeyInput').inputValue(), '');
    assert.ok(await page.locator('#runBtn').isDisabled());
    assert.deepEqual(errors, []);
    console.log('PASS two completed simulations with one key entry and no page reload');
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
