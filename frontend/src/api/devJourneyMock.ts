// Mock da jornada "Pagamento de faturas" para o bypass de desenvolvimento.
// Usado apenas pelas funções de src/api/index.ts quando isDevBypass() é true.
// Estado em memória: recarregar a página recomeça a jornada (e a fila do Checker).
import { mockDelay } from '../config/devBypass';
import type { DadoExtraido, DecisaoCheckerHistorico, Documento, ItemExtraido, JornadaPersistida, ProcessamentoDocumento, ResultadoCalculo } from '../types';

type Tipo = 'energia' | 'agua';
const FORMATOS = ['pdf', 'jpg', 'jpeg', 'png'];

// Fila do Checker começa com as faturas 126, 225 e 326 (outros Makers fictícios); 1 a 3 já foram decididas.
let nextId = 8;
const DEV_USUARIO = { id: 0, nome: 'Marcos Gomes', prefixo: '9090' }; // mesmo usuário de auth/devBypass.ts
const arquivos = new Map<number, File>();
let state: { documento: Documento; tipo: Tipo; processamento: ProcessamentoDocumento | null; calculo: ResultadoCalculo | null } | null = null;

const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v));
const snapshot = (): JornadaPersistida => state
  ? clone({ documento: state.documento, processamento: state.processamento, calculo: state.calculo })
  : { documento: null, processamento: null, calculo: null };

function requireDoc(id: number) {
  if (!state || state.documento.id_documento !== id) throw new Error('Modo DEV: documento não encontrado. Clique em "Nova fatura" e envie novamente.');
  return state;
}

const FIXTURES: Record<Tipo, { campos: [string, string][]; itens: [string, string, string][]; concessionaria: string }> = {
  energia: {
    concessionaria: 'Concessionária Demo Energia',
    campos: [
      ['tipo_documento', 'Energia elétrica'], ['valor_total', '1610.45'], ['data_vencimento', '15/11/2026'],
      ['competencia', '2026-10'], ['concessionaria', 'Concessionária Demo Energia'], ['unidade_consumidora', '7012345678'],
      ['consumo', '1250'], ['unidade_consumo', 'kWh'], ['codigo_barras', '83690000016 1 10450048100 5 00000000000 0 70123456782 3'],
      ['municipio', 'Recife'], ['uf', 'PE'],
    ],
    itens: [['TUSD', 'Uso do sistema de distribuição', '612.30'], ['TE', 'Energia consumida', '701.85'], ['ICMS', 'ICMS', '254.10'], ['ILUMINACAO_PUBLICA', 'Contribuição iluminação pública', '42.20']],
  },
  agua: {
    concessionaria: 'Concessionária Demo Saneamento',
    campos: [
      ['tipo_documento', 'Água e esgoto'], ['valor_total', '312.90'], ['data_vencimento', '20/11/2026'],
      ['competencia', '2026-10'], ['concessionaria', 'Concessionária Demo Saneamento'], ['unidade_consumidora', '0045871'],
      ['consumo', '38'], ['unidade_consumo', 'm³'], ['codigo_barras', '82650000003 1 12900481001 2 00000000000 0 00458710000 4'],
      ['municipio', 'Recife'], ['uf', 'PE'],
    ],
    itens: [['TARIFA_AGUA', 'Tarifa de água', '173.83'], ['TARIFA_ESGOTO', 'Tarifa de esgoto', '139.07']],
  },
};

function buildProcessamento(documento: Documento, tipo: Tipo, sobrescrever: Record<string, string> = {}, itensFx?: [string, string, string][]): ProcessamentoDocumento {
  const id_extracao = documento.id_documento + 5000;
  const fx = FIXTURES[tipo];
  const campos: DadoExtraido[] = fx.campos.map(([campo, padrao]) => [campo, sobrescrever[campo] ?? padrao]).map(([campo, valor], i) => ({
    id_dado_extraido: id_extracao * 100 + i, campo_identificado: campo, valor_extraido: valor, valor_normalizado: valor,
    nivel_confianca: '0.94', situacao_validacao: 'pendente', valor_validado: null, id_extracao,
  }));
  const itens: ItemExtraido[] = (itensFx ?? fx.itens).map(([tipo_normalizado, descricao, valor], i) => ({
    id_item_extraido: id_extracao * 100 + 50 + i, id_extracao, categoria: tipo, descricao_original: descricao, tipo_normalizado,
    quantidade: null, unidade: null, valor_unitario: null, valor, base_calculo: null, aliquota: null,
    nivel_confianca: '0.91', valor_validado: null, situacao_validacao: 'pendente',
  }));
  return {
    documento,
    extracao: {
      id_extracao, id_documento: documento.id_documento, data_processamento: new Date().toISOString(),
      nivel_confianca: '0.93', situacao_validacao: 'pendente', estrategia: documento.formato === 'pdf' ? 'text' : 'ocr',
      pendencias: [], permite_envio_validacao: true, bloqueia_calculo: false,
      resultado_validacao_documental: 'aprovado', historico_validacao_documental: [],
      evidencias_validacao_documental: { nome_concessionaria: fx.concessionaria },
    },
    campos_encontrados: campos, itens_encontrados: itens, confianca_geral: '0.93', situacao: 'processado',
    estrategia: documento.formato === 'pdf' ? 'text' : 'ocr',
  };
}

// ---- Fila do Checker -------------------------------------------------------------------------
type Envio = JornadaPersistida & { processamento: ProcessamentoDocumento; calculo: ResultadoCalculo };

function enviarParaFila(documento: Documento, processamento: ProcessamentoDocumento, calculo: ResultadoCalculo, maker: { id: number; nome: string }): Envio {
  processamento.extracao.situacao_validacao = 'processamento_concluido';
  processamento.extracao.historico_validacao_documental = [
    ...(processamento.extracao.historico_validacao_documental ?? []),
    { evento: 'CALCULO_DEMO', id_usuario: maker.id, usuario_nome: maker.nome, data: calculo.data_calculo, calculo },
  ];
  return { prefixo: DEV_USUARIO.prefixo, maker: maker.nome, documento, processamento, calculo };
}

type Pessoa = { id: number; nome: string };
const ANA: Pessoa = { id: 101, nome: 'Ana Paula Souza' }, CARLOS: Pessoa = { id: 102, nome: 'Carlos Lima' };
const MARCOS: Pessoa = { id: DEV_USUARIO.id, nome: DEV_USUARIO.nome }, CHECKER_DEMO: Pessoa = { id: 900, nome: 'Checker Demo' };

/** Fatura fictícia já conferida pelo Maker e calculada (pronta para o Checker). */
function seedEnvio(id: number, tipo: Tipo, maker: Pessoa, data: string, campos: Record<string, string> = {}, itens?: [string, string, string][]): Envio {
  const documento: Documento = { id_documento: id, tipo_documento: 'fatura', formato: 'pdf', data_recebimento: data, origem: 'upload', caminho_arquivo: `fatura_${id}.pdf`, id_conta: null };
  const p = buildProcessamento(documento, tipo, campos, itens);
  p.campos_encontrados.forEach(c => { c.situacao_validacao = 'validada'; c.valor_validado = c.valor_normalizado ?? c.valor_extraido ?? null; });
  p.itens_encontrados.forEach(i => { i.situacao_validacao = 'validada'; i.valor_validado = i.valor; });
  p.extracao.historico_validacao_documental = [{ evento: 'ENVIADO_PARA_VALIDACAO', data }];
  const valor = String(p.campos_encontrados.find(c => c.campo_identificado === 'valor_total')?.valor_validado ?? '0');
  const calculo: ResultadoCalculo = {
    data_calculo: data, valor_inicial: valor, valor_calculado: valor, situacao: 'validado',
    memoria_calculo: null, id_regra: null, id_conta: null, id_extracao: p.extracao.id_extracao, origem: 'documental_demo',
  };
  return enviarParaFila(documento, p, calculo, maker);
}

/** Data (DD/MM/AAAA) daqui a n dias: o vencimento fictício acompanha o dia atual. */
function venceEm(n: number) {
  const d = new Date();
  d.setDate(d.getDate() + n);
  return `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}/${d.getFullYear()}`;
}
const horasAtras = (h: number) => new Date(Date.now() - h * 3_600_000).toISOString();

/** Faturas fictícias aguardando o Checker (outros Makers: dá para aprovar ou devolver no modo DEV). */
function seedFila(): Envio[] {
  return [
    // Soma dos itens (R$ 111,20) difere do valor da fatura (R$ 102,33): "Diferença R$ 8,87".
    seedEnvio(126, 'agua', ANA, horasAtras(3), { valor_total: '102.33', data_vencimento: venceEm(2), consumo: '14' },
      [['TARIFA_AGUA', 'Tarifa de água', '62.00'], ['TARIFA_ESGOTO', 'Tarifa de esgoto', '49.20']]),
    seedEnvio(225, 'energia', CARLOS, horasAtras(20), { data_vencimento: venceEm(7) }),
    seedEnvio(326, 'agua', ANA, horasAtras(44), { data_vencimento: venceEm(12) }),
  ];
}
let fila: Envio[] = seedFila();

// ---- Histórico de conferências (mesmo formato de GET /documentos/jornada/checker/historico) ----
function linhaHistorico(envio: Envio, decisao: 'aprovado' | 'rejeitado', motivo: string, observacao: string, checker: Pessoa, data: string, rodada: number): DecisaoCheckerHistorico {
  const p = envio.processamento;
  const valor = (n: string) => { const c = p.campos_encontrados.find(f => f.campo_identificado === n); return c?.valor_validado ?? c?.valor_normalizado ?? c?.valor_extraido ?? ''; };
  const id = p.documento.id_documento;
  return {
    id_documento: id, rodada, fatura: rodada > 1 ? `${id}-${String.fromCharCode(64 + rodada)}` : String(id),
    tipo: /[aá]gua|saneamento/i.test(valor('tipo_documento')) ? 'agua' : 'energia', competencia: valor('competencia'), prefixo: envio.prefixo ?? DEV_USUARIO.prefixo,
    valor: String(envio.calculo.valor_inicial), valor_calculado: String(envio.calculo.valor_calculado), decisao, motivo, observacao,
    checker: checker.nome, maker: envio.maker ?? '', data_decisao: data,
    campos: p.campos_encontrados.map(c => ({ campo: c.campo_identificado, valor: c.valor_validado ?? c.valor_normalizado ?? c.valor_extraido ?? null })),
    itens: p.itens_encontrados.map(i => ({ id: i.id_item_extraido, tipo: i.tipo_normalizado, valor: String(i.valor_validado ?? i.valor) })),
  };
}
function seedHistorico(): DecisaoCheckerHistorico[] {
  return [
    linhaHistorico(seedEnvio(3, 'energia', MARCOS, '2026-11-03T18:10:00Z'), 'aprovado', '', '', CHECKER_DEMO, '2026-11-04T16:45:00Z', 1),
    // Fatura 2: devolvida (valor lido a maior), corrigida pelo Maker e autorizada na 2ª rodada (2-B).
    linhaHistorico(seedEnvio(2, 'agua', MARCOS, '2026-10-07T09:40:00Z', { competencia: '2026-09' }), 'aprovado', '', '', CHECKER_DEMO, '2026-10-07T10:02:00Z', 2),
    linhaHistorico(seedEnvio(2, 'agua', MARCOS, '2026-10-06T12:00:00Z', { valor_total: '318.40', competencia: '2026-09' }), 'rejeitado', 'Valor divergente',
      'Valor total não confere com a soma dos itens da fatura.', CHECKER_DEMO, '2026-10-06T18:20:00Z', 1),
    linhaHistorico(seedEnvio(1, 'energia', MARCOS, '2026-10-04T15:00:00Z', { valor_total: '1543.27', competencia: '2026-09' },
      [['TUSD', 'Uso do sistema de distribuição', '586.70'], ['TE', 'Energia consumida', '672.40'], ['ICMS', 'ICMS', '245.27'], ['ILUMINACAO_PUBLICA', 'Contribuição iluminação pública', '38.90']]),
      'aprovado', '', '', CHECKER_DEMO, '2026-10-05T14:20:00Z', 1),
  ];
}
let historico: DecisaoCheckerHistorico[] = seedHistorico();

/** Prefixo da demonstração: o relatório de consumo dele vem das faturas autorizadas no Checker. */
export const PREFIXO_DEMO = DEV_USUARIO.prefixo;
export type FaturaAutorizada = { prefixo: string; tipo: 'agua' | 'energia'; competencia: string; consumo: number; autorizadaEm: string };

export const devJourneyMock = {
  /** Consumo das faturas AUTORIZADAS pelo Checker (pendentes e devolvidas não entram). */
  faturasAutorizadas(): FaturaAutorizada[] {
    return historico.filter(h => h.decisao === 'aprovado').map(h => ({
      prefixo: h.prefixo, tipo: h.tipo === 'agua' ? 'agua' : 'energia', competencia: h.competencia,
      consumo: Number(h.campos.find(c => c.campo === 'consumo')?.valor ?? 0) || 0, autorizadaEm: h.data_decisao,
    }));
  },

  async filaChecker(): Promise<JornadaPersistida[]> {
    await mockDelay(400);
    return clone(fila.filter(j => j.processamento.extracao.situacao_validacao === 'processamento_concluido'));
  },

  async historicoChecker(): Promise<DecisaoCheckerHistorico[]> {
    await mockDelay(400);
    return clone(historico.slice().sort((a, b) => b.data_decisao.localeCompare(a.data_decisao)));
  },

  async decidirDocumento(id: number, decisao: 'aprovado' | 'rejeitado', observacao: string, motivo: string): Promise<JornadaPersistida> {
    await mockDelay(500);
    const envio = fila.find(j => j.documento?.id_documento === id);
    if (!envio || envio.processamento.extracao.situacao_validacao !== 'processamento_concluido') throw new Error('Fatura não está disponível para decisão');
    const criador = envio.processamento.extracao.historico_validacao_documental?.find(h => h.evento === 'CALCULO_DEMO')?.id_usuario;
    if (criador === DEV_USUARIO.id) throw new Error('O criador não pode decidir sobre a própria fatura');
    const situacao = decisao === 'aprovado' ? 'confirmada_checker' : 'rejeitada_checker';
    const evento = { evento: 'DECISAO_CHECKER', decisao, motivo, observacao, id_usuario: DEV_USUARIO.id, usuario_nome: DEV_USUARIO.nome, data: new Date().toISOString() };
    for (const extracao of [envio.processamento.extracao, state?.documento.id_documento === id ? state.processamento?.extracao : undefined]) {
      if (!extracao) continue;
      extracao.situacao_validacao = situacao;
      extracao.historico_validacao_documental = [...(extracao.historico_validacao_documental ?? []), evento];
    }
    // Devolvida: a jornada do Maker volta para correção.
    if (decisao === 'rejeitado' && state?.documento.id_documento === id) state.calculo = null;
    const rodada = historico.filter(h => h.id_documento === id).length + 1;
    historico = [linhaHistorico(envio, decisao, motivo, observacao, MARCOS, evento.data, rodada), ...historico];
    return clone(envio);
  },

  /** Arquivo enviado nesta sessão (para a prévia no Checker); faturas fictícias não têm arquivo. */
  arquivo(id: number): File | undefined { return arquivos.get(id); },

  async retomarJornada(): Promise<JornadaPersistida> { return snapshot(); },

  async jornadaDocumento(id: number): Promise<JornadaPersistida> { requireDoc(id); return snapshot(); },

  async uploadInicial(file: File): Promise<Documento> {
    await mockDelay();
    const formato = file.name.split('.').pop()?.toLowerCase() ?? '';
    if (!FORMATOS.includes(formato)) throw new Error('Formato não suportado. Envie um arquivo PDF, JPG ou PNG.');
    const documento: Documento = {
      id_documento: ++nextId, tipo_documento: 'fatura', formato: formato === 'jpeg' ? 'jpg' : formato,
      data_recebimento: new Date().toISOString(), origem: 'upload', caminho_arquivo: file.name, id_conta: null,
    };
    // Nome do arquivo com "agua"/"água" gera fatura de água; o resto, energia.
    state = { documento, tipo: /[aá]gua|saneamento/i.test(file.name) ? 'agua' : 'energia', processamento: null, calculo: null };
    arquivos.set(documento.id_documento, file);
    return clone(documento);
  },

  async processarInteligente(id: number): Promise<ProcessamentoDocumento> {
    await mockDelay();
    const s = requireDoc(id);
    s.processamento = buildProcessamento(s.documento, s.tipo);
    s.calculo = null;
    return clone(s.processamento);
  },

  async confirmarJornada(id: number, valores: Record<string, string>, enviar: boolean): Promise<JornadaPersistida> {
    await mockDelay();
    const s = requireDoc(id);
    const p = s.processamento;
    if (!p) throw new Error('Modo DEV: processe o documento antes de validar.');
    if (p.extracao.situacao_validacao === 'rejeitada_checker') {
      p.extracao.situacao_validacao = 'em_revisao';
      p.extracao.historico_validacao_documental = [...(p.extracao.historico_validacao_documental ?? []), { evento: 'CORRIGIDO_MAKER', usuario_nome: DEV_USUARIO.nome, data: new Date().toISOString() }];
    }
    for (const [key, value] of Object.entries(valores)) {
      const n = Number(key.slice(1));
      const campo = p.campos_encontrados.find(c => c.id_dado_extraido === n);
      if (campo) campo.valor_validado = value;
      const item = p.itens_encontrados.find(i => i.id_item_extraido === n);
      if (item) item.valor_validado = value;
    }
    if (enviar) {
      p.campos_encontrados.forEach(c => { c.situacao_validacao = 'validada'; });
      p.itens_encontrados.forEach(i => { i.situacao_validacao = 'validada'; });
      p.extracao.situacao_validacao = 'validada';
      p.extracao.historico_validacao_documental = [...(p.extracao.historico_validacao_documental ?? []), { evento: 'ENVIADO_PARA_VALIDACAO', data: new Date().toISOString() }];
    }
    s.calculo = null;
    return snapshot();
  },

  async calcularDocumento(id: number): Promise<ResultadoCalculo> {
    await mockDelay();
    const s = requireDoc(id);
    const p = s.processamento;
    if (!p || p.extracao.situacao_validacao !== 'validada') throw new Error('Modo DEV: envie a fatura para validação antes de calcular.');
    const total = p.campos_encontrados.find(c => c.campo_identificado === 'valor_total');
    const valor = String(total?.valor_validado ?? total?.valor_extraido ?? '0');
    s.calculo = {
      data_calculo: new Date().toISOString(), valor_inicial: valor, valor_calculado: valor, situacao: 'validado',
      memoria_calculo: null, id_regra: null, id_conta: null, id_extracao: p.extracao.id_extracao, origem: 'documental_demo',
    };
    // Calculada = enviada ao Checker: entra no topo da fila (reenvio substitui a anterior).
    const envio = enviarParaFila(s.documento, p, s.calculo, DEV_USUARIO);
    fila = [clone(envio), ...fila.filter(j => j.documento?.id_documento !== id)];
    return clone(s.calculo);
  },

  async novaFatura(): Promise<void> { state = null; },
};
