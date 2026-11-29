// Barra de filtros das telas Faturas e Checker: seletores (status, período, ano) passados como
// filhos, campo "Buscar fatura" e botão "Filtrar". Os filtros só valem ao clicar em Filtrar (ou Enter).
import type { ReactNode } from 'react';
import { Filter, Search } from 'lucide-react';
import type { OpcaoFiltro } from '../payment/FiltroSelect';

export type Periodo = 'todos' | '30d' | '3m' | '6m' | '12m';
export const PERIODOS: OpcaoFiltro<Periodo>[] = [
  { valor: 'todos', rotulo: 'Todos' }, { valor: '30d', rotulo: 'Últimos 30 dias' },
  { valor: '3m', rotulo: 'Últimos 3 meses' }, { valor: '6m', rotulo: 'Últimos 6 meses' }, { valor: '12m', rotulo: 'Últimos 12 meses' },
];
export const anoAtual = () => String(new Date().getFullYear());

/** A data está no período e no ano escolhidos? Datas inválidas só passam com "Todos" nos dois. */
export function noPeriodoEAno(data: Date, periodo: Periodo, ano: string) {
  if (periodo !== 'todos') {
    const inicio = new Date();
    if (periodo === '30d') inicio.setDate(inicio.getDate() - 30);
    else inicio.setMonth(inicio.getMonth() - Number(periodo.replace('m', '')));
    if (!(data.getTime() >= inicio.getTime())) return false;
  }
  return ano === 'todos' || String(data.getFullYear()) === ano;
}

/** "Todos os anos", o ano atual e os anos presentes nos dados, do mais recente ao mais antigo. */
export function opcoesAno(datas: Date[]): OpcaoFiltro<string>[] {
  const anos = new Set([anoAtual(), ...datas.filter(d => !isNaN(d.getTime())).map(d => String(d.getFullYear()))]);
  return [{ valor: 'todos', rotulo: 'Todos os anos' }, ...[...anos].sort((a, b) => b.localeCompare(a)).map(a => ({ valor: a, rotulo: a }))];
}

export function BarraFiltros({ rotulo, busca, onBusca, onFiltrar, children }: {
  /** Nome acessível do formulário. */
  rotulo: string; busca: string; onBusca: (busca: string) => void; onFiltrar: () => void; children: ReactNode;
}) {
  return (
    <form className="card filtros-barra" role="search" aria-label={rotulo} onSubmit={e => { e.preventDefault(); onFiltrar(); }}>
      {children}
      <label className="filtro filtro-busca">
        <span className="filtro-rotulo">Buscar fatura</span>
        <span className="filtros-busca">
          <Search size={18} aria-hidden="true" />
          <input type="search" value={busca} onChange={e => onBusca(e.target.value)} placeholder="Ex.: PE000126, tipo ou responsável" />
        </span>
      </label>
      <button type="submit" className="primary filtros-botao"><Filter size={18} aria-hidden="true" /> Filtrar</button>
    </form>
  );
}
