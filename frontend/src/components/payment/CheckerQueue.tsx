// Fila do Checker: busca + tabela (status, fatura, tipo, competência, prefixo, valor, conferência,
// Maker e data do envio). "Analisar" abre, logo abaixo da linha, o documento, os dados e a decisão.
import { useState } from 'react';
import { Check, ChevronDown, ChevronUp, CircleDashed, Droplet, RefreshCw, TriangleAlert, Undo2, Zap } from 'lucide-react';
import { api } from '../../api';
import { errorMessage } from '../../api/client';
import { money, useResource } from '../ui';
import { useAuth } from '../../auth/AuthContext';
import { isDevBypass } from '../../config/devBypass';
import { formatCompetenciaDisplay } from '../../utils/competencia';
import { conferirValor } from '../../utils/conferencia';
import { avisarFilaChecker } from '../../utils/checkerEventos';
import { Alert, DocumentaryAlerts } from './DocumentaryAlerts';
import { DocumentViewer } from './DocumentViewer';
import { CalculationSummary, itemLabels, labels } from './InvoiceSummary';
import type { JornadaPersistida, ProcessamentoDocumento } from '../../types';

export function checkerStatus(journey: JornadaPersistida) {
  switch (journey.processamento?.extracao.situacao_validacao) {
    case 'confirmada_checker': return { label: 'Aprovado', tone: 'approved' };
    case 'rejeitada_checker': return { label: 'Rejeitado', tone: 'rejected' };
    default: return { label: 'Pendente', tone: 'pending' };
  }
}
export function toggleCheckerCard(current: number | null, id: number) { return current === id ? null : id; }
function calculationTime(value: string) {
  return new Date(value + (/Z$|[+-]\d{2}:\d{2}$/.test(value) ? '' : 'Z')).getTime();
}
/** Data/hora no formato da fila: "25/11/2026, 09:49". */
export function formatarDataHora(value: string) {
  return new Date(calculationTime(value)).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });
}
export const normalizarBusca = (v: string) => v.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().trim();
export function sortCheckerQueue(journeys: JornadaPersistida[]) {
  return journeys.filter(j => j.processamento?.extracao.situacao_validacao === 'processamento_concluido' && j.calculo).slice().sort((a, b) => calculationTime(b.calculo!.data_calculo) - calculationTime(a.calculo!.data_calculo));
}

const MOTIVOS = ["Valor divergente", "Competência incorreta", "Vencimento incorreto", "Concessionária incorreta", "Unidade consumidora incorreta", "Prefixo incorreto", "Dados incompletos", "Outro"];
const COLUNAS = 10;
const VISIVEIS = 3; // linhas antes do "Ver mais"

function campo(result: ProcessamentoDocumento, ...names: string[]) {
  const found = names.map(name => result.campos_encontrados.find(f => f.campo_identificado === name)).find(Boolean);
  return found?.valor_validado ?? found?.valor_normalizado ?? found?.valor_extraido ?? '';
}
/** Dados de uma linha da fila (também usados pela busca). */
function resumoLinha(journey: JornadaPersistida) {
  const result = journey.processamento!;
  const tipoBruto = campo(result, 'categoria', 'tipo_servico', 'tipo_documento');
  const agua = /[aá]gua|saneamento/i.test(tipoBruto);
  const criador = result.extracao.historico_validacao_documental?.find(h => h.evento === 'CALCULO_DEMO');
  return {
    id: result.documento.id_documento,
    agua,
    tipo: agua ? 'Água' : /energia/i.test(tipoBruto) ? 'Energia' : tipoBruto || 'Não informado',
    competencia: campo(result, 'competencia') || '—',
    prefixo: journey.prefixo || campo(result, 'prefixo', 'agencia') || '—',
    valor: journey.calculo!.valor_inicial,
    maker: journey.maker || (criador?.id_usuario != null ? `Maker #${String(criador.id_usuario)}` : 'Não informado'),
    makerId: criador?.id_usuario,
    enviadoEm: formatarDataHora(journey.calculo!.data_calculo),
  };
}
function correspondeBusca(journey: JornadaPersistida, busca: string) {
  const termo = normalizarBusca(busca);
  if (!termo) return true;
  const l = resumoLinha(journey);
  return [l.tipo, l.competencia, formatCompetenciaDisplay(l.competencia), l.prefixo, l.maker, String(l.id)].some(v => normalizarBusca(v).includes(termo));
}

export function StatusIcone({ tone, label }: { tone: string; label: string }) {
  const p = { size: 16, 'aria-hidden': true } as const;
  return <span className={`checker-status-icone ${tone}`} title={label} role="img" aria-label={label}>
    {tone === 'approved' ? <Check {...p} /> : tone === 'rejected' ? <Undo2 {...p} /> : <CircleDashed {...p} />}
  </span>;
}
/** "Ver mais (N) ▾" / "Ver menos ▴" no rodapé das tabelas do Checker. */
export function VerMais({ aberto, restantes, onClick, contar = true }: { aberto: boolean; restantes: number; onClick: () => void; contar?: boolean }) {
  return <button type="button" className="checker-ver-mais" aria-expanded={aberto} onClick={onClick}>
    {aberto ? <>Ver menos <ChevronUp size={14} aria-hidden="true" /></> : <>Ver mais{contar ? ` (${restantes})` : ''} <ChevronDown size={14} aria-hidden="true" /></>}
  </button>;
}
function Conferencia({ result }: { result: ProcessamentoDocumento }) {
  const c = conferirValor(result);
  if (!c) return <span className="checker-conf neutra">Sem itens</span>;
  return c.confere
    ? <span className="checker-conf ok"><Check size={13} aria-hidden="true" /> Valores conferem</span>
    : <span className="checker-conf erro" title={`Soma dos itens ${money(c.soma)} × valor da fatura ${money(c.total)}`}><TriangleAlert size={13} aria-hidden="true" /> Diferença {money(c.diferenca)}</span>;
}

export function CheckerInvoice({ journey, reload, expanded, onToggle, usuarioId }: {
  journey: JornadaPersistida; reload: () => void; expanded: boolean; onToggle: () => void; usuarioId?: number;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [observacao, setObservacao] = useState('');
  const [motivo, setMotivo] = useState('');
  const result = journey.processamento;
  if (!result || !journey.calculo) return null;
  async function decide(decisao: 'aprovado' | 'rejeitado') {
    if (!result) return;
    if (decisao === 'rejeitado' && (!motivo || motivo === 'Outro' && !observacao.trim())) { setError('Informe o motivo da devolução. Para Outro, preencha a observação.'); return; }
    setBusy(true); setError('');
    try { await api.decidirDocumento(result.documento.id_documento, decisao, observacao, motivo); reload(); avisarFilaChecker(); }
    catch (e) { setError(errorMessage(e)); } finally { setBusy(false); }
  }
  const status = checkerStatus(journey);
  const l = resumoLinha(journey);
  const proprio = usuarioId !== undefined && l.makerId != null && Number(l.makerId) === usuarioId;
  const detalheId = `checker-detalhe-${l.id}`;
  const arquivo = api.arquivoDemo(l.id);
  return <>
    <tr className={expanded ? 'is-open' : undefined}>
      <td><StatusIcone tone={status.tone} label={status.label} /></td>
      <td>{l.id}</td>
      <td><span className={`checker-tipo ${l.agua ? 'agua' : 'energia'}`}>{l.agua ? <Droplet size={16} aria-hidden="true" /> : <Zap size={16} aria-hidden="true" />}{l.tipo}</span></td>
      <td>{l.competencia}</td>
      <td>{l.prefixo}</td>
      <td className="checker-valor">{money(l.valor)}</td>
      <td><Conferencia result={result} /></td>
      <td>{l.maker}</td>
      <td className="checker-data">{l.enviadoEm}</td>
      <td className="checker-acao">
        <button type="button" className="primary" aria-expanded={expanded} aria-controls={detalheId} onClick={onToggle}>
          {expanded ? 'Fechar' : status.tone === 'pending' ? 'Analisar' : 'Ver detalhes'}
        </button>
      </td>
    </tr>
    {expanded && <tr className="checker-detalhe" id={detalheId}>
      <td colSpan={COLUNAS}>
        <div className="checker-analise" role="region" aria-label={`Análise da fatura ${l.id}`}>
          {/* Modo DEV/demo: só há prévia dos arquivos enviados nesta sessão (sem backend). */}
          <DocumentViewer file={arquivo} documentId={isDevBypass() ? undefined : l.id} documentFormat={result.documento.formato} />
          <div className="checker-analise-dados">
            <h3>Dados da fatura</h3>
            <div className="table-wrap"><table className="checker-dados"><thead><tr><th>Campo</th><th>Extraído</th><th>Confirmado / corrigido</th></tr></thead><tbody>
              {result.campos_encontrados.map(f => {
                const corrigido = f.valor_validado != null && f.valor_validado !== (f.valor_normalizado ?? f.valor_extraido);
                return <tr key={f.id_dado_extraido} className={corrigido ? 'corrigido' : undefined}><td>{labels[f.campo_identificado] ?? f.campo_identificado.replaceAll('_', ' ')}</td><td>{f.valor_extraido}</td><td>{f.valor_validado}{corrigido && <small> (corrigido)</small>}</td></tr>;
              })}
              {result.itens_encontrados.map(i => <tr key={`i${i.id_item_extraido}`}><td>{itemLabels[i.tipo_normalizado] ?? i.tipo_normalizado}</td><td>{money(i.valor)}</td><td>{i.valor_validado != null ? money(i.valor_validado) : ''}</td></tr>)}
            </tbody></table></div>
            <CalculationSummary calculo={journey.calculo} />
            <DocumentaryAlerts extracao={result.extracao} confirmado />
            {result.extracao.situacao_validacao !== 'processamento_concluido' ? <p>Decisão final registrada.</p>
              : proprio ? <p className="checker-aviso">Você não pode autorizar faturas enviadas por você mesmo. Outro usuário Checker precisa analisar esta fatura.</p>
              : <div className="checker-decisao">
                  <div className="checker-decisao-campos">
                    <label>Motivo da devolução<select aria-label="Motivo da devolução" value={motivo} disabled={busy} onChange={e => setMotivo(e.target.value)}><option value="">Selecione</option>{MOTIVOS.map(m => <option key={m}>{m}</option>)}</select></label>
                    <label>Observação<input value={observacao} onChange={e => setObservacao(e.target.value)} disabled={busy} /></label>
                  </div>
                  <div className="actions">
                    <button type="button" disabled={busy} onClick={() => void decide('rejeitado')}>Devolver para ajuste</button>
                    <button type="button" className="primary" disabled={busy} onClick={() => void decide('aprovado')}>{busy ? 'Registrando…' : 'Aprovar'}</button>
                  </div>
                </div>}
            {result.extracao.historico_validacao_documental?.filter(h => h.evento === 'DECISAO_CHECKER').map((h, i) => <p key={i}>Decisão: {String(h.decisao)} · {String(h.usuario_nome ?? `Usuário #${String(h.id_usuario)}`)} · {String(h.data)} · {String(h.observacao ?? '')}</p>)}
            {error && <Alert variant="error">{error}</Alert>}
          </div>
        </div>
      </td>
    </tr>}
  </>;
}

export function CheckerQueue() {
  const { session } = useAuth();
  const r = useResource(api.filaChecker);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [busca, setBusca] = useState('');
  const [todas, setTodas] = useState(false);
  const fila = r.data ? sortCheckerQueue(r.data) : [];
  const filtradas = fila.filter(j => correspondeBusca(j, busca));
  // A linha em análise continua visível mesmo além das 3 primeiras.
  const linhas = todas ? filtradas : filtradas.filter((j, i) => i < VISIVEIS || j.processamento!.documento.id_documento === expandedId);
  return <section className="card checker-painel">
    <label className="checker-busca-label" htmlFor="checker-busca">Buscar pendência</label>
    <div className="checker-busca">
      <input id="checker-busca" type="search" placeholder="Tipo, competência, prefixo ou Maker" value={busca} onChange={e => setBusca(e.target.value)} />
      <button type="button" onClick={r.reload} disabled={r.loading}><RefreshCw size={15} aria-hidden="true" /> Atualizar</button>
    </div>
    {r.error && <Alert variant="error">{r.error}</Alert>}
    <div className="table-wrap">
      <table className="checker-tabela">
        <thead><tr>
          <th>Status</th><th>Fatura</th><th>Tipo</th><th>Competência</th><th>Prefixo</th><th>Valor</th><th>Conferência</th><th>Enviado por</th><th>Data do envio</th><th><span className="sr-only">Ações</span></th>
        </tr></thead>
        <tbody>
          {linhas.map(j => {
            const id = j.processamento!.documento.id_documento;
            return <CheckerInvoice key={id} journey={j} reload={r.reload} usuarioId={session?.usuario.id_usuario}
              expanded={expandedId === id} onToggle={() => setExpandedId(current => toggleCheckerCard(current, id))} />;
          })}
          {r.loading && !r.data && <tr><td colSpan={COLUNAS} className="checker-vazio" role="status">Carregando faturas…</td></tr>}
          {r.data && !filtradas.length && <tr><td colSpan={COLUNAS} className="checker-vazio">
            {busca.trim() ? `Nenhuma pendência encontrada para “${busca.trim()}”.` : 'Nenhuma fatura pendente de análise neste prefixo.'}
          </td></tr>}
        </tbody>
      </table>
    </div>
    {filtradas.length > VISIVEIS && <div className="checker-mais"><VerMais aberto={todas} restantes={filtradas.length - VISIVEIS} onClick={() => setTodas(t => !t)} /></div>}
  </section>;
}
