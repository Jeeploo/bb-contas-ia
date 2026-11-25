import type { ProcessamentoDocumento } from '../types';

export type ConferenciaValor = { confere: boolean; total: number; soma: number; diferenca: number };

/** Soma dos itens lidos × valor total da fatura (descontos subtraem). Indica se a leitura do valor
 *  é coerente com o documento; não é regra financeira. Sem itens ou sem valor: undefined. */
export function conferirValor(p: ProcessamentoDocumento): ConferenciaValor | undefined {
  const campo = ['valor_total', 'valor_original'].map(n => p.campos_encontrados.find(c => c.campo_identificado === n)).find(Boolean);
  const total = Number(campo?.valor_validado ?? campo?.valor_normalizado ?? campo?.valor_extraido ?? NaN);
  if (!p.itens_encontrados.length || !Number.isFinite(total)) return undefined;
  const soma = p.itens_encontrados.reduce((s, i) => s + (i.tipo_normalizado === 'DESCONTO' ? -1 : 1) * Number(i.valor_validado ?? i.valor), 0);
  if (!Number.isFinite(soma)) return undefined;
  const diferenca = Math.round(Math.abs(soma - total) * 100) / 100;
  return { confere: diferenca < 0.01, total, soma, diferenca };
}
