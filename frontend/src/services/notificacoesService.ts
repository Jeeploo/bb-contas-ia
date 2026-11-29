import { request } from "../api/client";

export type TipoNotificacao = 'devolvida' | 'autorizada' | 'vencimento' | 'sistema' | 'conferir';
export interface Notificacao {
  id: string;
  tipo: TipoNotificacao;
  titulo: string;
  detalhe: string;
  /** Fatura relacionada (null para avisos do sistema). */
  faturaId: number | null;
  criadaEm: string; // ISO 8601
  lida: boolean;
}

export const listarNotificacoes = () => request<Notificacao[]>('/notificacoes');
export const marcarComoLida = (id: string) =>
  request<void>(`/notificacoes/${encodeURIComponent(id)}/lida`, { method: 'PATCH' });
export const marcarTodasComoLidas = () =>
  request<void>('/notificacoes/marcar-lidas', { method: 'POST' });

/** Tela aberta ao clicar na notificação (ou no botão "Corrigir"/"Analisar"). */
export function destinoDaNotificacao(n: Notificacao): string {
  switch (n.tipo) {
    case 'devolvida': return n.faturaId ? `/pagamentos?fatura=${n.faturaId}` : '/pagamentos';
    case 'sistema': return '/pagamentos'; // correção acontece em Pagamentos
    case 'conferir': return '/aprovacoes';
    default: return '/faturas';
  }
}
