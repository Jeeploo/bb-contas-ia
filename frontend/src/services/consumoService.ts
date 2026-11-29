import { request } from "../api/client";
import type { OpcoesLocal, OpcoesPeriodo, Periodo } from "./relatoriosService";

export type TipoConsumo = "agua" | "energia";
interface Unidade { pfx: string; nome: string }

export interface FiltrosConsumo {
  periodo: Periodo;
  regiao: string;
  estado: string;
  cidade: string;
  agencia: string;
  superintendencia: string; // pfx
  diretoria: string; // pfx
}

export type OpcoesConsumo = OpcoesPeriodo & OpcoesLocal & {
  superintendencias: Unidade[];
  diretorias: Unidade[];
};

export interface LinhaConsumo {
  prefixo: string;
  nome: string;
  ano: number;
  mes: number;
  /** Consumo de cada tipo (água m³, energia kWh). */
  valores: Record<TipoConsumo, number>;
  superPfx: string;
  superNome: string;
  dirPfx: string;
  dirNome: string;
  atualizadoEm: string; // AAAA-MM-DD
  responsavel: string;
}

export interface RelatorioConsumo {
  totais: Record<TipoConsumo, number>;
  linhas: LinhaConsumo[];
}

// ---------------------------------------------------------------- API pública

export async function getOpcoesConsumo(): Promise<OpcoesConsumo> {
  return request<OpcoesConsumo>('/relatorios/consumo/filtros');
}

export async function getRelatorioConsumo(f: FiltrosConsumo): Promise<RelatorioConsumo> {
  const p = new URLSearchParams();
  p.set('periodo_tipo', f.periodo.tipo);
  if (f.periodo.tipo === 'mes') p.set('mes', f.periodo.mes);
  if (f.periodo.tipo === 'ano') p.set('ano', f.periodo.ano);
  if (f.periodo.tipo === 'intervalo') { p.set('data_inicio', f.periodo.de); p.set('data_fim', f.periodo.ate); }
  (['regiao', 'estado', 'cidade', 'agencia', 'superintendencia', 'diretoria'] as const).forEach((k) => { if (f[k]) p.set(k, f[k]); });
  return request<RelatorioConsumo>('/relatorios/consumo?' + p.toString());
}
