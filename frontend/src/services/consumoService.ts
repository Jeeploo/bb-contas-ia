import { request } from "../api/client";
import { urlRelatorioConsumo, type FiltrosFatura, type OpcoesLocal, type OpcoesPeriodo, type Periodo } from "./relatoriosService";

export type TipoConsumo = "agua" | "energia";
interface Unidade { pfx: string; nome: string }

export interface FiltrosConsumo extends FiltrosFatura {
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
  comparativos: Record<'regiao' | 'estado', ({ nome: string } & Record<TipoConsumo, number>)[]>;
}

// ---------------------------------------------------------------- API pública

export async function getOpcoesConsumo(): Promise<OpcoesConsumo> {
  return request<OpcoesConsumo>('/relatorios/consumo/filtros');
}

export const getRelatorioConsumo = (filtros: FiltrosConsumo) =>
  request<RelatorioConsumo>(urlRelatorioConsumo(filtros));
