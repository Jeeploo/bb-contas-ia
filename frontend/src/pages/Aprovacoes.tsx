import { CheckerQueue } from '../components/payment/CheckerQueue';
import { HistoricoConferencias } from '../components/payment/HistoricoConferencias';

export function Aprovacoes() {
  return <>
    <div className="page-title"><h1>Aprovações</h1></div>
    <CheckerQueue />
    <h2 className="checker-secao-titulo" id="historico-titulo">Histórico de conferências</h2>
    <HistoricoConferencias />
  </>;
}
