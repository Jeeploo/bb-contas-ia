// Notificações do sino do header.
// Hoje usa o mock (mocks/notificacoesMock.ts) em memória: recarregar a página volta ao estado inicial.
// Para ligar na API, troque só o corpo das três funções abaixo (listar, marcar uma, marcar todas).
import { notificacoesChecker, notificacoesMaker } from '../mocks/notificacoesMock';

export type TipoNotificacao = 'devolvida' | 'autorizada' | 'vencimento' | 'sistema' | 'conferir';
export type PerfilNotificacao = 'maker' | 'checker';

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

/** Checker = função com "checker" (ex.: "Gerente checker" no backend DEMO). */
export function perfilDaFuncao(funcao?: string | null): PerfilNotificacao {
  return /checker/i.test(funcao ?? '') ? 'checker' : 'maker';
}

// ---------------------------------------------------------------- Mock em memória
const dados: Record<PerfilNotificacao, Notificacao[] | null> = { maker: null, checker: null };
const doPerfil = (p: PerfilNotificacao) => (dados[p] ??= p === 'checker' ? notificacoesChecker() : notificacoesMaker());
const copia = (l: Notificacao[]) => l.map(n => ({ ...n }));

// ---------------------------------------------------------------- API pública
// TODO (API): GET /notificacoes, PATCH /notificacoes/{id}/lida, POST /notificacoes/marcar-lidas.

export async function listarNotificacoes(perfil: PerfilNotificacao): Promise<Notificacao[]> {
  return copia(doPerfil(perfil)).sort((a, b) => b.criadaEm.localeCompare(a.criadaEm));
}

export async function marcarComoLida(perfil: PerfilNotificacao, id: string): Promise<void> {
  const n = doPerfil(perfil).find(x => x.id === id);
  if (n) n.lida = true;
}

export async function marcarTodasComoLidas(perfil: PerfilNotificacao): Promise<void> {
  doPerfil(perfil).forEach(n => { n.lida = true; });
}

/** Tela aberta ao clicar na notificação (ou no botão "Corrigir"/"Analisar"). */
export function destinoDaNotificacao(n: Notificacao): string {
  switch (n.tipo) {
    case 'devolvida': case 'sistema': return '/pagamentos'; // correção acontece em Pagamentos
    case 'conferir': return '/aprovacoes';
    default: return '/faturas';
  }
}
