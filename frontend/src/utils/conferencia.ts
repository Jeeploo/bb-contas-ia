import type { ProcessamentoDocumento } from '../types';

export type ConferenciaValor = { confere: boolean; total: number; soma: number; diferenca: number };

/** Soma dos itens × valor total (descontos subtraem). Sem itens ou sem valor: undefined. */
export function conferirItens(totalBruto: string | null | undefined, itens: { tipo: string; valor: string | number | null | undefined }[]): ConferenciaValor | undefined {
  const total = Number(totalBruto ?? NaN);
  if (!itens.length || !Number.isFinite(total)) return undefined;
  const soma = itens.reduce((s, i) => s + (i.tipo === 'DESCONTO' ? -1 : 1) * Number(i.valor), 0);
  if (!Number.isFinite(soma)) return undefined;
  const diferenca = Math.round(Math.abs(soma - total) * 100) / 100;
  return { confere: diferenca < 0.01, total, soma, diferenca };
}

/** Soma dos itens lidos × valor total da fatura (descontos subtraem). Indica se a leitura do valor
 *  é coerente com o documento; não é regra financeira. Sem itens ou sem valor: undefined. */
export function conferirValor(p: ProcessamentoDocumento): ConferenciaValor | undefined {
  const campo = ['valor_total', 'valor_original'].map(n => p.campos_encontrados.find(c => c.campo_identificado === n)).find(Boolean);
  return conferirItens(campo?.valor_validado ?? campo?.valor_normalizado ?? campo?.valor_extraido,
    p.itens_encontrados.map(i => ({ tipo: i.tipo_normalizado, valor: i.valor_validado ?? i.valor })));
}
