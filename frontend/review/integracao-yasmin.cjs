/* Executar contra a API e o PostgreSQL local preenchido por seed_publicacao_demo.py. */
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const frontend = process.env.TEST_FRONTEND_URL;
const api = process.env.TEST_API_URL;
const access = JSON.parse(readFileSync(process.env.TEST_DEMO_ACCESS_FILE, 'utf8'));

async function login(page, matricula) {
  await page.goto(frontend);
  await page.getByRole('combobox', { name: 'Matrícula' }).selectOption(matricula);
  await page.getByLabel('Senha', { exact: true }).fill(access[matricula].senha);
  await page.getByLabel('2º fator').fill(access[matricula].segundo_fator);
  await page.getByRole('button', { name: 'Entrar' }).click();
  await page.getByRole('heading', { name: /Boas-vindas/ }).waitFor();
}

async function run() {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH });
  try {
    const maker = await browser.newPage();
    maker.setDefaultTimeout(12_000);
    const failures = [];
    maker.on('pageerror', err => failures.push(err.message));
    await maker.goto(`${frontend}/faturas`);
    await maker.getByRole('heading', { name: 'Acesse sua conta' }).waitFor();
    assert.equal((await maker.request.get(`${api}/api/v1/faturas`)).status(), 401);
    await login(maker, 'DEMO-maker');
    await maker.getByRole('link', { name: 'Faturas', exact: true }).click();
    await maker.getByRole('columnheader', { name: 'Valor calculado' }).waitFor();
    await maker.getByRole('img', { name: 'Revisão necessária' }).first().waitFor();
    assert.equal((await maker.request.get(`${api}/api/v1/documentos/jornada/checker`)).status(), 403);

    await maker.getByRole('link', { name: 'Relatórios', exact: true }).click();
    await maker.getByRole('link', { name: /Financeiros/ }).click();
    await maker.getByRole('region', { name: 'Gasto total' }).getByText(/R\$/).waitFor();
    await maker.getByRole('button', { name: /Filtrar/ }).click();
    await maker.getByLabel('Tipo de conta').selectOption('energia');
    await maker.getByRole('button', { name: 'Aplicar filtros' }).click();
    await maker.getByText('Fora do filtro').waitFor();
    await maker.reload();
    await maker.getByText('Fora do filtro').waitFor();
    await maker.getByRole('link', { name: 'Relatórios', exact: true }).click();
    await maker.getByRole('link', { name: /Sustentabilidade/ }).click();
    await maker.getByRole('button', { name: 'Consumo (m³)', exact: true }).waitFor();
    await maker.getByRole('button', { name: /Consumo de energia/i }).click();
    await maker.getByRole('button', { name: 'Consumo (kWh)', exact: true }).waitFor();

    const checker = await browser.newPage();
    checker.setDefaultTimeout(12_000);
    checker.on('pageerror', err => failures.push(err.message));
    await login(checker, 'DEMO-checker');
    await checker.getByRole('link', { name: /Checker/ }).click();
    const pendente = checker.getByRole('button', { name: 'Analisar', exact: true }).first();
    await pendente.click();
    const analise = checker.getByRole('region', { name: /Análise da fatura/ });
    const id = Number((await analise.getAttribute('aria-label')).match(/\d+/)[0]);
    const documento = await checker.request.get(`${api}/api/v1/documentos/${id}/arquivo`);
    assert.equal(documento.status(), 200);
    assert.match(documento.headers()['content-type'], /^image\/png/);
    const motivo = analise.getByLabel('Motivo da devolução');
    await motivo.selectOption({ index: 1 });
    const aguardando = checker.waitForResponse(r => r.url().endsWith(`/${id}/decisao-checker`));
    await analise.getByRole('button', { name: 'Devolver para ajuste' }).click();
    assert.equal((await aguardando).status(), 200);

    // A notificação leva ao documento exato, mesmo quando há outras devoluções no prefixo.
    await maker.reload();
    await maker.getByRole('button', { name: /^Notificações/ }).click();
    const ultima = maker.getByRole('dialog', { name: 'Notificações' }).getByRole('button', { name: /Corrigir/ }).first();
    await ultima.click();
    await maker.waitForURL(`**/pagamentos?fatura=${id}`);
    await maker.getByRole('button', { name: 'Editar Valor da fatura' }).click();
    await maker.getByRole('textbox', { name: 'Valor da fatura' }).fill('199,00');
    await maker.getByRole('button', { name: 'Salvar Valor da fatura' }).click();
    await maker.getByRole('button', { name: 'Confirmar e enviar ao Checker' }).click();
    await maker.getByRole('dialog', { name: 'Fatura enviada para validação' }).waitFor();
    await maker.getByRole('button', { name: 'OK', exact: true }).click();
    await checker.reload();
    await checker.getByRole('button', { name: 'Analisar', exact: true }).first().click();
    const aprovada = checker.waitForResponse(r => r.url().endsWith(`/${id}/decisao-checker`));
    await checker.getByRole('button', { name: 'Aprovar', exact: true }).click();
    assert.equal((await aprovada).status(), 200);
    const historico = await (await checker.request.get(`${api}/api/v1/documentos/jornada/checker/historico`)).json();
    assert.deepEqual(historico.filter(d => d.id_documento === id).map(d => d.decisao), ['aprovado', 'rejeitado']);
    const troca = checker.waitForResponse(r => r.url().endsWith('/auth/prefixo'));
    await checker.getByLabel('Prefixo ativo').selectOption({ label: 'PAU-DEMO' });
    assert.equal((await troca).status(), 200);
    await checker.reload();
    assert.equal((await checker.request.get(`${api}/api/v1/documentos/${id}/arquivo`)).status(), 403);
    assert.deepEqual(failures, []);
    console.log('Chromium: sessão, faturas, filtros, consumo, devolução, notificação, reenvio, aprovação e prefixo verificados.');
  } finally {
    await browser.close();
  }
}
run().catch(error => { console.error(error); process.exitCode = 1; });
