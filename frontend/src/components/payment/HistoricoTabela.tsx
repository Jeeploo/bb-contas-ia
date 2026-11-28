// Tabela de histórico compartilhada por Checker ("Histórico de conferências") e Faturas
// ("Histórico de faturas"): filtros (período, ano, situação, busca), tabela, "Ver" (detalhe),
// "Ver mais" e exportação em CSV. Cada tela passa sua configuração de rótulos.
import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { Check, Download, Droplet, Eye, Undo2, Zap } from 'lucide-react';
import { api } from '../../api';
import { money } from '../ui';
import { isDevBypass } from '../../config/devBypass';
import { formatCompetenciaDisplay } from '../../utils/competencia';
import { Alert } from './DocumentaryAlerts';
import { DocumentViewer } from './DocumentViewer';
import { itemLabels, labels } from './InvoiceSummary';
import { FiltroSelect, type OpcaoFiltro } from './FiltroSelect';
import { StatusIcone, VerMais, formatarDataHora, normalizarBusca } from './CheckerQueue';
import type { DecisaoCheckerHistorico } from '../../types';

/** aprovado = autorizada/validada; rejeitado = devolvida. Faturas aguardando o Checker não entram no histórico. */
export type Situacao = 'aprovado' | 'rejeitado';

export interface LinhaHistorico {
  chave: string; id_documento: number; fatura: string; rodada: number; situacao: Situacao;
  tipo: 'agua' | 'energia'; competencia: string; prefixo: string; valor: string | null; valor_calculado: string | null;
  maker: string; checker: string; motivo: string; observacao: string;
  /** Data da decisão do Checker. */
  data: string;
  campos: { campo: string; valor: string | null }[]; itens: { id: number; tipo: string; valor: string }[];
}

export interface ConfigHistorico {
  /** Filtro de situação: rótulo ("Decisão"/"Status"), opção "todas" e opções na ordem do menu. */
  filtro: { rotulo: string; todas: string; opcoes: { situacao: Situacao; rotulo: string }[] };
  /** Texto do selo de cada situação na tabela. */
  selo: Record<Situacao, string>;
  colunaSituacao: string;
  colunaData: string;
  /** Cabeçalho da coluna de ícones; vazio = só para leitores de tela (evita dois "Status"). */
  colunaIcone: string;
  arquivoCsv: string;
}

// ---------------------------------------------------------------- Conversão dos dados da API

const tipoDe = (v: string) => /[aá]gua|saneamento/i.test(v) ? 'agua' : 'energia';

/** Uma linha por decisão do Checker. */
export function linhasDeDecisoes(decisoes: DecisaoCheckerHistorico[]): LinhaHistorico[] {
  return decisoes.map(h => ({
    chave: `${h.fatura}|${h.data_decisao}`, id_documento: h.id_documento, fatura: h.fatura, rodada: h.rodada,
    situacao: h.decisao === 'aprovado' ? 'aprovado' : 'rejeitado', tipo: tipoDe(h.tipo), competencia: h.competencia,
    prefixo: h.prefixo, valor: h.valor, valor_calculado: h.valor_calculado, maker: h.maker, checker: h.checker,
    motivo: h.motivo, observacao: h.observacao, data: h.data_decisao, campos: h.campos, itens: h.itens,
  }));
}

// ---------------------------------------------------------------- Tela

type Periodo = '30d' | '3m' | '6m' | '12m';
const COLUNAS = 10;
const INICIAIS = 3, PASSO = 10;
const PERIODOS: OpcaoFiltro<Periodo>[] = [
  { valor: '30d', rotulo: '30 dias' }, { valor: '3m', rotulo: '3 meses' },
  { valor: '6m', rotulo: '6 meses' }, { valor: '12m', rotulo: '12 meses' },
];
const TOM: Record<Situacao, string> = { aprovado: 'approved', rejeitado: 'rejected' };
const SELO: Record<Situacao, string> = { aprovado: 'ok', rejeitado: 'erro' };
const ICONE_FILTRO: Record<Situacao, ReactNode> = {
  aprovado: <span className="filtro-icone ok" aria-hidden="true"><Check size={10} strokeWidth={3.5} /></span>,
  rejeitado: <span className="filtro-icone erro" aria-hidden="true"><Undo2 size={10} strokeWidth={3.5} /></span>,
};

const tipoTexto = (h: LinhaHistorico) => h.tipo === 'agua' ? 'Água' : 'Energia';
const dataDe = (iso: string) => new Date(/Z$|[+-]\d{2}:\d{2}$/.test(iso) ? iso : iso + 'Z');

function inicioPeriodo(p: Periodo) {
  const d = new Date();
  if (p === '30d') d.setDate(d.getDate() - 30);
  else d.setMonth(d.getMonth() - Number(p.replace('m', '')));
  return d;
}

/** CSV (separador ";" e BOM, para abrir certo no Excel em português). */
function exportarCsv(linhas: LinhaHistorico[], config: ConfigHistorico) {
  const cab = ['Fatura', 'Tipo', 'Competência', 'Prefixo', 'Valor', 'Valor calculado', config.colunaSituacao, 'Motivo', 'Observação', 'Enviado por', 'Conferido por', config.colunaData];
  const num = (v: string | null) => v ? Number(v).toFixed(2).replace('.', ',') : '';
  const celula = (v: string) => /[";\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
  const corpo = linhas.map(h => [h.fatura, tipoTexto(h), h.competencia, h.prefixo, num(h.valor), num(h.valor_calculado),
    config.selo[h.situacao], h.motivo, h.observacao, h.maker, h.checker, formatarDataHora(h.data)]);
  const csv = '﻿' + [cab, ...corpo].map(l => l.map(c => celula(String(c ?? ''))).join(';')).join('\r\n');
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url; a.download = `${config.arquivoCsv}-${new Date().toISOString().slice(0, 10)}.csv`;
  document.body.appendChild(a); a.click(); a.remove();
  URL.revokeObjectURL(url);
}

/** Documento, decisão e dados conferidos de uma decisão do Checker (também usado em CheckerPainel). */
export function DetalheDecisao({ h, config }: { h: LinhaHistorico; config: ConfigHistorico }) {
  const arquivo = api.arquivoDemo(h.id_documento);
  return (
    <div className="checker-analise" role="region" aria-label={`Detalhes da fatura ${h.fatura}`}>
      <DocumentViewer file={arquivo} documentId={isDevBypass() ? undefined : h.id_documento} />
      <div className="checker-analise-dados">
        <h3>Decisão</h3>
        <dl className="historico-decisao">
          <div><dt>{config.colunaSituacao}</dt><dd>{config.selo[h.situacao]}</dd></div>
          <div><dt>Conferido por</dt><dd>{h.checker || 'Não informado'}</dd></div>
          <div><dt>Data da decisão</dt><dd>{formatarDataHora(h.data)}</dd></div>
          <div><dt>Valor calculado</dt><dd>{h.valor_calculado ? money(h.valor_calculado) : '—'}</dd></div>
          {h.motivo && <div><dt>Motivo da devolução</dt><dd>{h.motivo}</dd></div>}
          {h.observacao && <div className="historico-decisao-largo"><dt>Observação</dt><dd>{h.observacao}</dd></div>}
        </dl>
        <h3>Dados conferidos</h3>
        <div className="table-wrap"><table className="checker-dados"><thead><tr><th>Campo</th><th>Valor no momento da decisão</th></tr></thead><tbody>
          {h.campos.map((c, i) => <tr key={`c${i}`}><td>{labels[c.campo] ?? c.campo.replaceAll('_', ' ')}</td><td>{c.campo === 'competencia' && c.valor ? formatCompetenciaDisplay(c.valor) : ['valor_total', 'valor_original'].includes(c.campo) && c.valor && Number.isFinite(Number(c.valor)) ? money(c.valor) : c.valor ?? '—'}</td></tr>)}
          {h.itens.map(i => <tr key={`i${i.id}`}><td>{itemLabels[i.tipo] ?? i.tipo}</td><td>{Number.isFinite(Number(i.valor)) ? money(i.valor) : i.valor}</td></tr>)}
        </tbody></table></div>
      </div>
    </div>
  );
}

export function HistoricoTabela({ linhas, carregando, erro, config, buscaInicial = '', rotuloId }: {
  linhas?: LinhaHistorico[]; carregando: boolean; erro: string; config: ConfigHistorico; buscaInicial?: string; rotuloId?: string;
}) {
  const [periodo, setPeriodo] = useState<Periodo>('3m');
  const [ano, setAno] = useState('todos');
  const [situacao, setSituacao] = useState<Situacao | 'todas'>('todas');
  const [busca, setBusca] = useState(buscaInicial);
  const [limite, setLimite] = useState(INICIAIS);
  const [aberta, setAberta] = useState<string | null>(null);
  useEffect(() => { setLimite(INICIAIS); }, [periodo, ano, situacao, busca]);

  const opcoesSituacao: OpcaoFiltro<Situacao | 'todas'>[] = useMemo(() => [
    { valor: 'todas', rotulo: config.filtro.todas },
    ...config.filtro.opcoes.map(o => ({ valor: o.situacao, rotulo: o.rotulo, icone: ICONE_FILTRO[o.situacao] })),
  ], [config]);
  const dados = useMemo(() => (linhas ?? []).slice().sort((a, b) => dataDe(b.data).getTime() - dataDe(a.data).getTime()), [linhas]);
  const anos: OpcaoFiltro<string>[] = useMemo(() => [
    { valor: 'todos', rotulo: 'Todos os anos' },
    ...[...new Set([new Date().getFullYear(), ...dados.map(h => dataDe(h.data).getFullYear())])].sort((a, b) => b - a).map(a => ({ valor: String(a), rotulo: String(a) })),
  ], [dados]);
  const filtradas = useMemo(() => {
    const inicio = inicioPeriodo(periodo).getTime();
    const termo = normalizarBusca(busca);
    return dados.filter(h => {
      const d = dataDe(h.data);
      if (d.getTime() < inicio) return false;
      if (ano !== 'todos' && String(d.getFullYear()) !== ano) return false;
      if (situacao !== 'todas' && h.situacao !== situacao) return false;
      return !termo || [h.fatura, tipoTexto(h), h.competencia, formatCompetenciaDisplay(h.competencia), h.maker, h.prefixo, config.selo[h.situacao]]
        .some(v => normalizarBusca(v).includes(termo));
    });
  }, [dados, periodo, ano, situacao, busca, config]);
  const visiveis = filtradas.filter((h, i) => i < limite || h.chave === aberta);
  const tudo = limite >= filtradas.length;

  return (
    <section className="card checker-painel historico-painel" aria-labelledby={rotuloId}>
      <div className="historico-filtros">
        <FiltroSelect rotulo="Período" valor={periodo} opcoes={PERIODOS} onChange={setPeriodo} />
        <FiltroSelect rotulo="Ano" valor={ano} opcoes={anos} onChange={setAno} />
        <FiltroSelect rotulo={config.filtro.rotulo} valor={situacao} opcoes={opcoesSituacao} onChange={setSituacao} />
        <label className="filtro filtro-busca">
          <span className="filtro-rotulo">Buscar</span>
          <input type="search" placeholder="Fatura, tipo, competência ou Maker" value={busca} onChange={e => setBusca(e.target.value)} />
        </label>
      </div>
      {erro && <Alert variant="error">{erro}</Alert>}
      <div className="table-wrap">
        <table className="checker-tabela">
          <thead><tr>
            <th>{config.colunaIcone || <span className="sr-only">Ícone de status</span>}</th><th>Fatura</th><th>Tipo</th><th>Competência</th><th>Prefixo</th><th>Valor</th>
            <th>{config.colunaSituacao}</th><th>Enviado por</th><th>{config.colunaData}</th><th><span className="sr-only">Ações</span></th>
          </tr></thead>
          <tbody>
            {visiveis.map(h => {
              const aberto = aberta === h.chave, id = `historico-${h.chave.replace(/\W+/g, '-')}`;
              return [
                <tr key={h.chave} className={aberto ? 'is-open' : undefined}>
                  <td><StatusIcone tone={TOM[h.situacao]} label={config.selo[h.situacao]} /></td>
                  <td>{h.fatura}</td>
                  <td><span className={`checker-tipo ${h.tipo}`}>{h.tipo === 'agua' ? <Droplet size={16} aria-hidden="true" /> : <Zap size={16} aria-hidden="true" />}{tipoTexto(h)}</span></td>
                  <td>{h.competencia || '—'}</td>
                  <td>{h.prefixo}</td>
                  <td className="checker-valor">{h.valor ? money(h.valor) : '—'}</td>
                  <td><span className={`checker-conf ${SELO[h.situacao]}`}>{config.selo[h.situacao]}</span></td>
                  <td>{h.maker || 'Não informado'}</td>
                  <td className="checker-data">{formatarDataHora(h.data)}</td>
                  <td className="checker-acao">
                    <button type="button" className="checker-btn-ver" aria-expanded={aberto} aria-controls={id} onClick={() => setAberta(aberto ? null : h.chave)}>
                      <Eye size={15} aria-hidden="true" /> {aberto ? 'Fechar' : 'Ver'}
                    </button>
                  </td>
                </tr>,
                aberto && <tr key={`${h.chave}-detalhe`} className="checker-detalhe" id={id}><td colSpan={COLUNAS}><DetalheDecisao h={h} config={config} /></td></tr>,
              ];
            })}
            {carregando && !linhas && <tr><td colSpan={COLUNAS} className="checker-vazio" role="status">Carregando histórico…</td></tr>}
            {linhas && !filtradas.length && <tr><td colSpan={COLUNAS} className="checker-vazio">Nenhuma fatura encontrada com esses filtros.</td></tr>}
          </tbody>
        </table>
      </div>
      <div className="checker-mais historico-rodape">
        {filtradas.length > INICIAIS && <VerMais aberto={tudo} restantes={filtradas.length - limite} contar={false}
          onClick={() => setLimite(l => tudo ? INICIAIS : l + PASSO)} />}
        <button type="button" className="checker-exportar" disabled={!filtradas.length} onClick={() => exportarCsv(filtradas, config)}>
          <Download size={14} aria-hidden="true" /> Exportar relatório
        </button>
      </div>
    </section>
  );
}
