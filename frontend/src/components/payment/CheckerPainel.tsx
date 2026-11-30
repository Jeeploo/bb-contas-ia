// Tela Checker: uma tabela com as faturas pendentes de validação (fila) e as já decididas
// (histórico), filtradas por status, período, ano e busca. Pendentes primeiro e, em cada grupo,
// o vencimento mais próximo primeiro. Rodapé com o total exibido e "Exportar relatório" (CSV).
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Calendar, Download, Info, Layers } from 'lucide-react';
import { api } from '../../api';
import { money, useResource } from '../ui';
import { useAuth } from '../../auth/AuthContext';
import { ouvirFilaChecker } from '../../utils/checkerEventos';
import { conferirItens, conferirValor, type ConferenciaValor } from '../../utils/conferencia';
import { BarraFiltros, PERIODOS, anoAtual, noPeriodoEAno, opcoesAno, type Periodo } from '../filtros/BarraFiltros';
import { DataVencimento, codigoFatura, dataVencimento } from '../faturas/Vencimento';
import { FiltroSelect, type OpcaoFiltro } from './FiltroSelect';
import { Alert } from './DocumentaryAlerts';
import { CheckerInvoice, COLUNAS_CHECKER, ConferenciaSelo, StatusIcone, TipoFatura, dataDoServidor, normalizarBusca, resumoLinha, sortCheckerQueue } from './CheckerQueue';
import { DetalheDecisao, linhasDeDecisoes, type LinhaHistorico } from './HistoricoTabela';
import { CONFIG_CHECKER } from './HistoricoConferencias';
import type { JornadaPersistida } from '../../types';

type Situacao = 'pendente' | 'aprovado' | 'rejeitado';
type FiltroSituacao = Situacao | 'todas';
interface Filtros { situacao: FiltroSituacao; periodo: Periodo; ano: string; busca: string }

interface Linha {
  chave: string; situacao: Situacao; codigo: string; agua: boolean; tipo: string; competencia: string; prefixo: string;
  valor: string | number | null; conferencia?: ConferenciaValor; maker: string; checker: string; vencimento?: Date;
  /** Envio ao Checker (pendente) ou decisão (autorizada/devolvida): base do período e do ano. */
  data: Date;
  journey?: JornadaPersistida; historico?: LinhaHistorico;
}

const SITUACOES: OpcaoFiltro<FiltroSituacao>[] = [
  { valor: 'pendente', rotulo: 'Pendente de validação' }, { valor: 'aprovado', rotulo: 'Autorizadas' },
  { valor: 'rejeitado', rotulo: 'Devolvidas' }, { valor: 'todas', rotulo: 'Todos' },
];
const ROTULO: Record<Situacao, string> = { pendente: 'Pendente de validação', aprovado: 'Autorizada', rejeitado: 'Devolvida ao Maker' };
const TOM: Record<Situacao, string> = { pendente: 'pending', aprovado: 'approved', rejeitado: 'rejected' };
const PRIORIDADE: Record<Situacao, number> = { pendente: 0, rejeitado: 1, aprovado: 2 };
/** Texto do rodapé: "Exibindo N …" no singular e no plural. */
const CONTAGEM: Record<FiltroSituacao, [string, string]> = {
  pendente: ['fatura pendente de validação', 'faturas pendentes de validação'],
  aprovado: ['fatura autorizada', 'faturas autorizadas'],
  rejeitado: ['fatura devolvida', 'faturas devolvidas'],
  todas: ['fatura', 'faturas'],
};
const filtrosIniciais = (): Filtros => ({ situacao: 'pendente', periodo: 'todos', ano: anoAtual(), busca: '' });

function linhaPendente(journey: JornadaPersistida): Linha {
  const l = resumoLinha(journey);
  return {
    chave: `p-${l.id}`, situacao: 'pendente', codigo: l.codigo, agua: l.agua, tipo: l.tipo, competencia: l.competencia,
    prefixo: l.prefixo, valor: l.valor, conferencia: conferirValor(journey.processamento!), maker: l.maker, checker: '',
    vencimento: l.vencimento, data: l.enviado, journey,
  };
}

function linhaDecidida(h: LinhaHistorico): Linha {
  const campo = (nome: string) => h.campos.find(c => c.campo === nome)?.valor ?? '';
  const rodada = h.fatura.includes('-') ? h.fatura.slice(h.fatura.indexOf('-')) : ''; // "-B" na 2ª rodada
  return {
    chave: `h-${h.chave}`, situacao: h.situacao, codigo: codigoFatura(campo('uf'), h.id_documento) + rodada,
    agua: h.tipo === 'agua', tipo: h.tipo === 'agua' ? 'Água' : 'Energia', competencia: h.competencia, prefixo: h.prefixo,
    valor: h.valor, conferencia: conferirItens(campo('valor_total') || campo('valor_original'), h.itens),
    maker: h.maker || 'Não informado', checker: h.checker, vencimento: dataVencimento(campo('data_vencimento')),
    data: dataDoServidor(h.data), historico: h,
  };
}

/** CSV das linhas exibidas (separador ";" e BOM, para abrir certo no Excel em português). */
function exportarCsv(linhas: Linha[]) {
  const cab = ['Fatura', 'Status', 'Tipo', 'Competência', 'Prefixo', 'Valor', 'Conferência', 'Enviado por', 'Conferido por', 'Vencimento', 'Data do envio/decisão', 'Motivo', 'Observação'];
  const num = (v: string | number | null) => v != null && v !== '' && Number.isFinite(Number(v)) ? Number(v).toFixed(2).replace('.', ',') : '';
  const conf = (c?: ConferenciaValor) => !c ? 'Sem itens' : c.confere ? 'Valores conferem' : `Diferença ${money(c.diferenca)}`;
  const celula = (v: string) => /[";\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
  const corpo = linhas.map(l => [l.codigo, ROTULO[l.situacao], l.tipo, l.competencia, l.prefixo, num(l.valor), conf(l.conferencia),
    l.maker, l.checker, l.vencimento?.toLocaleDateString('pt-BR') ?? '', l.data.toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }),
    l.historico?.motivo ?? '', l.historico?.observacao ?? '']);
  const csv = '﻿' + [cab, ...corpo].map(r => r.map(c => celula(String(c ?? ''))).join(';')).join('\r\n');
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url; a.download = `checker-${new Date().toISOString().slice(0, 10)}.csv`;
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(url);
}

/** Linha de uma fatura já decidida: "Ver detalhes" abre o documento e a decisão. */
function LinhaDecidida({ linha: l, expanded, onToggle }: { linha: Linha; expanded: boolean; onToggle: () => void }) {
  const id = `checker-${l.chave.replace(/\W+/g, '-')}`;
  return <>
    <tr className={expanded ? 'is-open' : undefined}>
      <td><StatusIcone tone={TOM[l.situacao]} label={ROTULO[l.situacao]} /></td>
      <td className="fatura-codigo">{l.codigo}</td>
      <td><TipoFatura agua={l.agua} tipo={l.tipo} /></td>
      <td>{l.prefixo}</td>
      <td className="checker-valor">{l.valor != null && l.valor !== '' ? money(l.valor) : '—'}</td>
      <td><ConferenciaSelo c={l.conferencia} /></td>
      <td>{l.maker}</td>
      <td><DataVencimento data={l.vencimento} /></td>
      <td className="checker-acao">
        <button type="button" aria-expanded={expanded} aria-controls={id} onClick={onToggle}>{expanded ? 'Fechar' : 'Ver detalhes'}</button>
      </td>
    </tr>
    {expanded && l.historico && <tr className="checker-detalhe" id={id}><td colSpan={COLUNAS_CHECKER}><DetalheDecisao h={l.historico} config={CONFIG_CHECKER} /></td></tr>}
  </>;
}

export function CheckerPainel() {
  const { session } = useAuth();
  const fila = useResource(api.filaChecker);
  const historico = useResource(api.historicoChecker);
  const { reload: recarregarFila } = fila;
  const { reload: recarregarHistorico } = historico;
  // Uma decisão tira a fatura da fila e cria a linha no histórico: recarrega os dois.
  const recarregar = useCallback(() => { recarregarFila(); recarregarHistorico(); }, [recarregarFila, recarregarHistorico]);
  useEffect(() => ouvirFilaChecker(recarregar), [recarregar]);

  // Rascunho = o que está nos campos; filtros = o que foi aplicado em "Filtrar".
  const [rascunho, setRascunho] = useState(filtrosIniciais);
  const [filtros, setFiltros] = useState(rascunho);
  const alterar = (p: Partial<Filtros>) => setRascunho(f => ({ ...f, ...p }));
  const [aberta, setAberta] = useState<string | null>(null);
  const alternar = (chave: string) => setAberta(a => a === chave ? null : chave);

  const linhas = useMemo(() => [
    ...(fila.data ? sortCheckerQueue(fila.data).map(linhaPendente) : []),
    ...(historico.data ? linhasDeDecisoes(historico.data).map(linhaDecidida) : []),
  ], [fila.data, historico.data]);
  const anos = useMemo(() => opcoesAno(linhas.map(l => l.data)), [linhas]);

  const visiveis = useMemo(() => {
    const termo = normalizarBusca(filtros.busca);
    return linhas
      .filter(l => (filtros.situacao === 'todas' || l.situacao === filtros.situacao)
        && noPeriodoEAno(l.data, filtros.periodo, filtros.ano)
        && (!termo || [l.codigo, l.tipo, l.competencia, l.prefixo, l.maker, l.checker, ROTULO[l.situacao]].some(v => normalizarBusca(v).includes(termo))))
      .sort((a, b) => PRIORIDADE[a.situacao] - PRIORIDADE[b.situacao]
        || (a.vencimento?.getTime() ?? Infinity) - (b.vencimento?.getTime() ?? Infinity)
        || b.data.getTime() - a.data.getTime());
  }, [linhas, filtros]);

  const carregando = (fila.loading && !fila.data) || (historico.loading && !historico.data);
  const erro = fila.error || historico.error;
  const [singular, plural] = CONTAGEM[filtros.situacao];

  return <>
    <BarraFiltros rotulo="Filtrar faturas do Checker" busca={rascunho.busca} onBusca={busca => alterar({ busca })} onFiltrar={() => setFiltros(rascunho)}>
      <FiltroSelect rotulo="Status" icone={<Layers size={18} />} valor={rascunho.situacao} opcoes={SITUACOES} onChange={situacao => alterar({ situacao })} />
      <FiltroSelect rotulo="Período" icone={<Calendar size={18} />} valor={rascunho.periodo} opcoes={PERIODOS} onChange={periodo => alterar({ periodo })} />
      <FiltroSelect rotulo="Ano" icone={<Calendar size={18} />} valor={rascunho.ano} opcoes={anos} onChange={ano => alterar({ ano })} />
    </BarraFiltros>

    <section className="card checker-painel" aria-label="Faturas do Checker">
      {erro && <Alert variant="error">{erro}</Alert>}
      <div className="table-wrap">
        <table className="checker-tabela">
          <thead><tr>
            <th>Status</th><th>Fatura</th><th>Tipo</th><th>Prefixo</th><th>Valor</th><th>Conferência</th>
            <th>Enviado por</th><th>Vencimento</th><th className="checker-acao-titulo">Ação</th>
          </tr></thead>
          <tbody>
            {visiveis.map(l => l.journey
              ? <CheckerInvoice key={l.chave} journey={l.journey} reload={recarregar} usuarioId={session?.usuario.id_usuario}
                  expanded={aberta === l.chave} onToggle={() => alternar(l.chave)} />
              : <LinhaDecidida key={l.chave} linha={l} expanded={aberta === l.chave} onToggle={() => alternar(l.chave)} />)}
            {!visiveis.length && <tr><td colSpan={COLUNAS_CHECKER} className="checker-vazio" role={carregando ? 'status' : undefined}>
              {carregando ? 'Carregando faturas…' : 'Nenhuma fatura encontrada com esses filtros.'}
            </td></tr>}
          </tbody>
        </table>
      </div>
      <div className="checker-rodape">
        <span className="checker-contagem" role="status">
          <Info size={16} aria-hidden="true" /> Exibindo {visiveis.length} {visiveis.length === 1 ? singular : plural}.
        </span>
        <button type="button" className="checker-exportar" disabled={!visiveis.length} onClick={() => exportarCsv(visiveis)}>
          <Download size={16} aria-hidden="true" /> Exportar relatório
        </button>
      </div>
    </section>
  </>;
}
