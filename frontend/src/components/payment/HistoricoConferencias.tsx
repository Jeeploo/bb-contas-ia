// Históricos que usam a mesma tabela (HistoricoTabela), ambos com as decisões já tomadas pelo Checker:
//  - Checker: "Autorizada" / "Devolvida ao Maker", filtro "Decisão";
//  - Faturas: "Validada" / "Revisão necessária", filtro "Status".
// Faturas ainda aguardando o Checker ficam só na fila do Checker, não no histórico.
import { useEffect, useMemo } from 'react';
import { api } from '../../api';
import { useResource } from '../ui';
import { ouvirFilaChecker } from '../../utils/checkerEventos';
import { HistoricoTabela, linhasDeDecisoes, type ConfigHistorico } from './HistoricoTabela';

export const CONFIG_CHECKER: ConfigHistorico = {
  filtro: { rotulo: 'Decisão', todas: 'Todas', opcoes: [{ situacao: 'aprovado', rotulo: 'Autorizadas' }, { situacao: 'rejeitado', rotulo: 'Devolvidas' }] },
  selo: { aprovado: 'Autorizada', rejeitado: 'Devolvida ao Maker' },
  colunaSituacao: 'Decisão', colunaData: 'Data da decisão', colunaIcone: 'Status', arquivoCsv: 'historico-conferencias',
};

const CONFIG_FATURAS: ConfigHistorico = {
  filtro: {
    rotulo: 'Status', todas: 'Todos',
    opcoes: [{ situacao: 'aprovado', rotulo: 'Validadas' }, { situacao: 'rejeitado', rotulo: 'Revisão necessária' }],
  },
  selo: { aprovado: 'Validada', rejeitado: 'Revisão necessária' },
  colunaSituacao: 'Status', colunaData: 'Data da decisão', colunaIcone: '', arquivoCsv: 'historico-faturas',
};

/** Checker: uma linha por decisão. */
export function HistoricoConferencias() {
  const r = useResource(api.historicoChecker);
  const { reload } = r;
  useEffect(() => ouvirFilaChecker(reload), [reload]);
  const linhas = useMemo(() => r.data && linhasDeDecisoes(r.data), [r.data]);
  return <HistoricoTabela linhas={linhas} carregando={r.loading} erro={r.error} config={CONFIG_CHECKER} rotuloId="historico-titulo" />;
}

/** Faturas: faturas já decididas pelo Checker (validadas ou devolvidas para revisão). */
export function HistoricoFaturas({ buscaInicial }: { buscaInicial?: string }) {
  const r = useResource(api.historicoChecker);
  const { reload } = r;
  useEffect(() => ouvirFilaChecker(reload), [reload]);
  const linhas = useMemo(() => r.data && linhasDeDecisoes(r.data), [r.data]);
  return <HistoricoTabela linhas={linhas} carregando={r.loading} erro={r.error} config={CONFIG_FATURAS} buscaInicial={buscaInicial} rotuloId="historico-faturas-titulo" />;
}
