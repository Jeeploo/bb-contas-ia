import { apiBase } from '../api/config';
import { request } from "../api/client";

interface Regiao { id: string; nome: string }
interface Estado extends Regiao { regiao: string }
interface Cidade extends Regiao { estado: string }
interface Agencia extends Regiao { cidade: string }
interface Mes { id: string; curto: string; longo: string }

export const MES_PADRAO = new Date().toISOString().slice(0, 7);
export const periodoMensal = (opcoes: OpcoesPeriodo): Extract<Periodo, { tipo: 'mes' }> =>
  ({ tipo: 'mes', mes: opcoes.meses.at(-1)?.id ?? MES_PADRAO });

export type TipoConta = '' | 'energia' | 'agua';

/** Período codificado em texto (vai para a URL):
 *  "2026-10" = mês • "2026" = ano • "2026-03-01_2026-08-31" = intervalo. */
export type Periodo =
  | { tipo: 'todos' }
  | { tipo: 'mes'; mes: string }
  | { tipo: 'ano'; ano: string }
  | { tipo: 'intervalo'; de: string; ate: string };

export interface FiltrosFatura {
  concessionaria: string;
  situacao: string;
}

export interface FiltrosFinanceiros extends FiltrosFatura {
  periodo: Periodo;
  regiao: string;
  estado: string;
  cidade: string;
  agencia: string;
  conta: TipoConta;
}

/** Opções de período (compartilhadas pelas páginas de Relatórios). */
export interface OpcoesPeriodo {
  meses: Mes[];
  concessionarias: string[];
  anos: string[];
  /** Limites para o intervalo personalizado (AAAA-MM-DD). */
  dataMin: string;
  dataMax: string;
}

/** Opções da cascata Região → Estado → Cidade → Agência. */
export interface OpcoesLocal {
  regioes: Regiao[];
  estados: Estado[];
  cidades: Cidade[];
  agencias: Pick<Agencia, 'id' | 'nome' | 'cidade'>[];
}

export type OpcoesFiltroFinanceiro = OpcoesPeriodo & OpcoesLocal;

export interface Indicador {
  valor: number;
  anterior: number | null;
  /** Variação percentual vs. período anterior (ex.: -5.2). null quando não há período anterior. */
  variacao: number | null;
}

export interface PontoEvolucao {
  mes: string;
  rotulo: string;
  energia: number;
  agua: number;
  total: number;
  faturas: number;
}

export type NivelLocal = 'regiao' | 'estado' | 'cidade' | 'agencia';

export interface ItemLocal {
  id: string;
  nome: string;
  energia: number;
  agua: number;
  total: number;
  faturas: number;
}

export interface RelatorioFinanceiro {
  /** null = tipo de conta excluído pelo filtro "Tipo de conta". */
  kpis: { original: Indicador; total: Indicador; energia: Indicador | null; agua: Indicador | null; faturas: Indicador };
  ranking: ItemLocal[];
  situacoes: Record<'validada' | 'em_processamento' | 'revisao_necessaria' | 'cancelada' | 'rejeitada', number>;
  devolucoes: number;
  bloqueadas: number;
  horasAteAprovacao: number | null;
  evolucao: PontoEvolucao[];
  porLocal: { nivel: NivelLocal; itens: ItemLocal[] };
}

// ---------------------------------------------------------------- Período

export const PERIODO_PADRAO: Periodo = { tipo: 'todos' };

export const FILTROS_PADRAO: FiltrosFinanceiros = {
  periodo: PERIODO_PADRAO, regiao: '', estado: '', cidade: '', agencia: '', conta: '', concessionaria: '', situacao: '',
};

export function periodoParaTexto(p: Periodo): string {
  if (p.tipo === 'todos') return 'todos';
  return p.tipo === 'mes' ? p.mes : p.tipo === 'ano' ? p.ano : `${p.de}_${p.ate}`;
}

export function textoParaPeriodo(s: string | null): Periodo | null {
  if (!s) return null;
  if (s === 'todos') return PERIODO_PADRAO;
  if (/^\d{4}-\d{2}$/.test(s)) return { tipo: 'mes', mes: s };
  if (/^\d{4}$/.test(s)) return { tipo: 'ano', ano: s };
  const m = /^(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})$/.exec(s);
  return m ? { tipo: 'intervalo', de: m[1], ate: m[2] } : null;
}

export const mesmoPeriodo = (a: Periodo, b: Periodo) => periodoParaTexto(a) === periodoParaTexto(b);

/** Período válido para as opções disponíveis? (mês existente, ano existente, intervalo dentro dos limites e em ordem) */
export function periodoValido(p: Periodo, o: OpcoesPeriodo): boolean {
  if (p.tipo === 'todos') return true;
  if (p.tipo === 'mes') return o.meses.some((m) => m.id === p.mes);
  if (p.tipo === 'ano') return o.anos.includes(p.ano);
  return !!p.de && !!p.ate && p.de <= p.ate && p.de >= o.dataMin && p.ate <= o.dataMax;
}

// ---------------------------------------------------------------- Cascata

/** Garante Região → Estado → Cidade → Agência coerentes; filhos incoerentes viram "Todos". */
export function normalizarLocal<T extends Pick<FiltrosFinanceiros, 'regiao' | 'estado' | 'cidade' | 'agencia'>>(f: T, o: OpcoesLocal): T {
  const regiao = o.regioes.some((r) => r.id === f.regiao) ? f.regiao : '';
  const estado = o.estados.some((e) => e.id === f.estado && (!regiao || e.regiao === regiao)) ? f.estado : '';
  const cidadesOk = opcoesCidade(o, regiao, estado);
  const cidade = cidadesOk.some((c) => c.id === f.cidade) ? f.cidade : '';
  const agencia = opcoesAgencia(o, regiao, estado, cidade).some((a) => a.id === f.agencia) ? f.agencia : '';
  return { ...f, regiao, estado, cidade, agencia };
}

export const opcoesEstado = (o: OpcoesLocal, regiao: string) =>
  o.estados.filter((e) => !regiao || e.regiao === regiao);

export function opcoesCidade(o: OpcoesLocal, regiao: string, estado: string) {
  const ufs = new Set(opcoesEstado(o, regiao).map((e) => e.id));
  return o.cidades.filter((c) => (estado ? c.estado === estado : ufs.has(c.estado)));
}

export function opcoesAgencia(o: OpcoesLocal, regiao: string, estado: string, cidade: string) {
  const cidades = new Set(opcoesCidade(o, regiao, estado).map((c) => c.id));
  return o.agencias.filter((a) => (cidade ? a.cidade === cidade : cidades.has(a.cidade)));
}

// ---------------------------------------------------------------- API pública

export async function getOpcoesFiltroFinanceiro(): Promise<OpcoesFiltroFinanceiro> {
  return request<OpcoesFiltroFinanceiro>('/relatorios/financeiros/filtros');
}

type ConsultaRelatorio = Omit<FiltrosFinanceiros, 'conta'> & {
  conta?: TipoConta;
  superintendencia?: string;
  diretoria?: string;
};

function consultaRelatorio(filtros: ConsultaRelatorio) {
  const p = new URLSearchParams();
  const per = filtros.periodo;
  p.set('periodo_tipo', per.tipo);
  if (per.tipo === 'mes') p.set('mes', per.mes);
  if (per.tipo === 'ano') p.set('ano', per.ano);
  if (per.tipo === 'intervalo') { p.set('data_inicio', per.de); p.set('data_fim', per.ate); }
  (['regiao', 'estado', 'cidade', 'agencia', 'conta', 'concessionaria', 'situacao', 'superintendencia', 'diretoria'] as const).forEach((k) => { if (filtros[k]) p.set(k, filtros[k]); });
  return p.toString();
}

export const urlRelatorioFinanceiro = (filtros: ConsultaRelatorio) => '/relatorios/financeiros?' + consultaRelatorio(filtros);
export const urlRelatorioConsumo = (filtros: ConsultaRelatorio) => '/relatorios/consumo?' + consultaRelatorio(filtros);
export function urlExportacao(filtros: ConsultaRelatorio, somenteConsumo = false) {
  const params = new URLSearchParams(consultaRelatorio(filtros));
  if (somenteConsumo) params.set('somente_consumo', 'true');
  return apiBase(import.meta.env.VITE_API_URL) + '/relatorios/exportacao?' + params;
}

export const getRelatorioFinanceiro = (filtros: FiltrosFinanceiros) =>
  request<RelatorioFinanceiro>(urlRelatorioFinanceiro(filtros));
