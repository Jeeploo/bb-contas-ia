// Notificações FICTÍCIAS do sino do header (ver services/notificacoesService.ts).
// Datas relativas ao momento em que a página abre, para "5 min", "2 h", "ontem" e "3 dias".
import type { Notificacao } from '../services/notificacoesService';

const MIN = 60_000, HORA = 60 * MIN, DIA = 24 * HORA;
const ha = (ms: number) => new Date(Date.now() - ms).toISOString();

/** Perfil Maker: resultado das faturas enviadas, vencimentos e avisos do sistema. */
export function notificacoesMaker(): Notificacao[] {
  return [
    { id: 'm1', tipo: 'devolvida', titulo: 'Fatura 6 devolvida', detalhe: 'Diferença de R$ 9,67', faturaId: 6, criadaEm: ha(5 * MIN), lida: false },
    { id: 'm2', tipo: 'autorizada', titulo: 'Pagamento autorizado', detalhe: 'Fatura 3 · R$ 1.610,45', faturaId: 3, criadaEm: ha(2 * HORA), lida: false },
    { id: 'm3', tipo: 'vencimento', titulo: 'Vence em 3 dias', detalhe: 'Fatura 5 · Energia', faturaId: 5, criadaEm: ha(DIA), lida: false },
    { id: 'm4', tipo: 'sistema', titulo: 'Sistema atualizado', detalhe: 'Pagamento agora em 2 etapas', faturaId: null, criadaEm: ha(3 * DIA), lida: true },
  ];
}

/** Perfil Checker: o principal é "Nova fatura para conferir" (botão "Analisar"). */
export function notificacoesChecker(): Notificacao[] {
  return [
    { id: 'c1', tipo: 'conferir', titulo: 'Nova fatura para conferir', detalhe: 'Fatura 6 · Água · R$ 102,33', faturaId: 6, criadaEm: ha(5 * MIN), lida: false },
    { id: 'c2', tipo: 'conferir', titulo: 'Nova fatura para conferir', detalhe: 'Fatura 5 · Energia · R$ 1.610,45', faturaId: 5, criadaEm: ha(2 * HORA), lida: false },
    { id: 'c3', tipo: 'vencimento', titulo: 'Vence em 3 dias', detalhe: 'Fatura 5 · Energia', faturaId: 5, criadaEm: ha(DIA), lida: false },
    { id: 'c4', tipo: 'sistema', titulo: 'Sistema atualizado', detalhe: 'Pagamento agora em 2 etapas', faturaId: null, criadaEm: ha(3 * DIA), lida: true },
  ];
}
