// Tela Faturas: filtros (período, ano, status, busca) aplicados em "Filtrar" e tabela com
// pendências primeiro (revisão necessária → em processamento → validadas) e, em cada grupo,
// o vencimento mais próximo primeiro.
import { useLocation, useSearchParams } from 'react-router-dom';
import { useEffect, useMemo } from 'react';
import { Calendar, Layers } from 'lucide-react';
import { pageState } from '../api/cache';
import { usePageState } from '../utils/usePageState';
import { api } from '../api';
import { useResource, money } from '../components/ui';
import { StatusBadge, getStatusFatura, type StatusFatura } from '../components/faturas/StatusFatura';
import { Vencimento, codigoFatura, dataVencimento } from '../components/faturas/Vencimento';
import { BarraFiltros, PERIODOS, noPeriodoEAno, opcoesAno, type Periodo } from '../components/filtros/BarraFiltros';
import { FiltroSelect, type OpcaoFiltro } from '../components/payment/FiltroSelect';
import { TipoFatura } from '../components/payment/CheckerQueue';
import './faturas.css';

type FiltroStatus = StatusFatura['id'] | 'todos';
interface Filtros { periodo: Periodo; ano: string; status: FiltroStatus; busca: string }

const COLUNAS = ['Status', 'Fatura', 'Tipo', 'Prefixo', 'Valor original', 'Valor calculado', 'Solicitado por', 'Confirmado por', 'Vencimento'];
const STATUS: OpcaoFiltro<FiltroStatus>[] = [
  { valor: 'todos', rotulo: 'Todos' },
  { valor: 'revisao_necessaria', rotulo: 'Revisão necessária' },
  { valor: 'em_processamento', rotulo: 'Em processamento' },
  { valor: 'validada', rotulo: 'Validada' },
  { valor: 'rejeitada', rotulo: 'Rejeitada' },
  { valor: 'cancelada', rotulo: 'Cancelada' },
];
const PRIORIDADE: Record<StatusFatura['id'], number> = { revisao_necessaria: 0, em_processamento: 1, desconhecido: 2, validada: 3, rejeitada: 4, cancelada: 5 };

const tipoLabel = (tipo: string) => tipo === 'agua' ? 'Água' : tipo === 'energia' ? 'Energia' : 'Não identificado';
const semAcento = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

/** Filtros iniciais; a busca do topo (?busca=) procura em todo o período. */
const filtrosIniciais = (busca: string): Filtros => busca
  ? { periodo: 'todos', ano: 'todos', status: 'todos', busca }
  : { periodo: 'todos', ano: 'todos', status: 'todos', busca: '' };

export function InvoiceHistory() {
  const r = useResource(api.faturas, '/faturas');
  const { key } = useLocation();
  const [params] = useSearchParams();
  const buscaUrl = params.get('busca') ?? '';
  // Rascunho = o que está nos campos; filtros = o que foi aplicado em "Filtrar".
  const [rascunho, setRascunho] = usePageState('faturas:filtros-edicao', () => filtrosIniciais(buscaUrl));
  const [filtros, setFiltros] = usePageState('faturas:filtros', () => rascunho);
  useEffect(() => {
    if (!buscaUrl || pageState.get('faturas:busca-url') === key) return;
    pageState.set('faturas:busca-url', key);
    const f = filtrosIniciais(buscaUrl);
    setRascunho(f);
    setFiltros(f);
  }, [buscaUrl, key, setRascunho, setFiltros]);
  const alterar = (p: Partial<Filtros>) => setRascunho(f => ({ ...f, ...p }));

  const linhas = useMemo(() => (r.data ?? []).map(f => ({
    ...f, statusInfo: getStatusFatura(f.status), codigo: codigoFatura(f.uf, f.id_fatura),
    vencimento: dataVencimento(f.data_vencimento), confirmacao: new Date(f.data_confirmacao ?? f.atualizado_em),
  })), [r.data]);
  const anos = useMemo(() => opcoesAno(linhas.map(l => l.confirmacao)), [linhas]);

  const visiveis = useMemo(() => {
    const termo = semAcento(filtros.busca.trim());
    return linhas
      .filter(l => noPeriodoEAno(l.confirmacao, filtros.periodo, filtros.ano)
        && (filtros.status === 'todos' || l.statusInfo.id === filtros.status)
        && (!termo || semAcento([l.codigo, l.id_fatura, tipoLabel(l.tipo), l.competencia, l.prefixo,
          l.solicitado_por, l.confirmado_por, l.statusInfo.label].join(' ')).includes(termo)))
      .sort((a, b) => PRIORIDADE[a.statusInfo.id] - PRIORIDADE[b.statusInfo.id]
        || (a.vencimento?.getTime() ?? Infinity) - (b.vencimento?.getTime() ?? Infinity)
        || b.confirmacao.getTime() - a.confirmacao.getTime());
  }, [linhas, filtros]);

  return <>
    <div className="page-title">
      <h1>Faturas</h1>
      <p>Acompanhe faturas enviadas para conferência e pendências de revisão.</p>
    </div>

    <BarraFiltros rotulo="Filtrar faturas" busca={rascunho.busca} onBusca={busca => alterar({ busca })} onFiltrar={() => setFiltros(rascunho)}>
      <FiltroSelect rotulo="Período" icone={<Calendar size={18} />} valor={rascunho.periodo} opcoes={PERIODOS} onChange={periodo => alterar({ periodo })} />
      <FiltroSelect rotulo="Ano" icone={<Calendar size={18} />} valor={rascunho.ano} opcoes={anos} onChange={ano => alterar({ ano })} />
      <FiltroSelect rotulo="Status" icone={<Layers size={18} />} valor={rascunho.status} opcoes={STATUS} onChange={status => alterar({ status })} />
    </BarraFiltros>

    <section className="card faturas-lista" aria-label="Lista de faturas">
      {r.loading && <p role="status">Carregando…</p>}
      {r.error && <p role="alert">{r.error}<button onClick={r.reload}>Tentar novamente</button></p>}
      <div className="table-wrap faturas-table">
        <table>
          <thead><tr>{COLUNAS.map(h => <th key={h} scope="col">{h}</th>)}</tr></thead>
          <tbody>
            {visiveis.map(f => (
              <tr key={f.id_fatura}>
                <td><StatusBadge status={f.statusInfo} /></td>
                <td className="fatura-codigo">{f.codigo}</td>
                <td><TipoFatura agua={f.tipo === 'agua'} tipo={tipoLabel(f.tipo)} /></td>
                <td>{f.prefixo}</td>
                <td>{f.valor_original === null ? "—" : money(f.valor_original)}</td>
                <td>{f.valor_calculado === null ? "—" : money(f.valor_calculado)}</td>
                <td>{f.solicitado_por}</td>
                <td>{f.confirmado_por}</td>
                <td><Vencimento data={f.vencimento} status={f.status_operacional} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!r.loading && !r.error && !visiveis.length && <p className="faturas-vazio">Nenhuma fatura encontrada com esses filtros.</p>}
    </section>
  </>;
}
