import { CheckerPainel } from '../components/payment/CheckerPainel';

export function Aprovacoes() {
  return <>
    <div className="page-title">
      <h1>Checker</h1>
      <p>Faturas pendentes de validação, priorizadas pelo vencimento.</p>
    </div>
    <CheckerPainel />
  </>;
}
