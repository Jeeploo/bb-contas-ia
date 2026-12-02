// Pagamento de faturas em 2 etapas:
//  1) Upload da fatura — ao escolher o arquivo, a leitura começa sozinha;
//  2) Resumo da fatura — conferência, edição no próprio card e "Confirmar e enviar ao Checker"
//     (confirma os dados e calcula no backend; a fatura entra na fila do Checker).
// Após o envio não há tela de confirmação: um popup avisa e a jornada volta ao upload.
import { ProcessingState } from '../components/payment/ProcessingState';
import type { ProcessingPhase } from '../utils/processingProgress';
import { journeyStep } from '../utils/journey';
import { conferirValor } from '../utils/conferencia';
import { cachedValue, invalidateResources } from '../api/cache';
import { AssociarConcessionariaModal, type OpcaoConcessionaria } from '../components/payment/ConcessionariaReview';
import { Alert, DocumentaryAlerts, canSubmitReview } from "../components/payment/DocumentaryAlerts";
import { useAuth } from "../auth/AuthContext";
import { useSearchParams } from "react-router-dom";
import { useEffect, useState } from "react";
import { formatCompetenciaDisplay, parseCompetenciaDisplay } from "../utils/competencia";
import { api } from "../api";
import { errorMessage } from "../api/client";
import { money } from "../components/ui";
import { PaymentStepper } from "../components/payment/PaymentStepper";
import { UploadArea } from "../components/payment/UploadArea";
import { ResumoCampos, type ResumoCampo } from "../components/payment/ResumoCampos";
import { DocumentViewer } from "../components/payment/DocumentViewer";
import { regiaoDaUf } from "../components/payment/MapaRegiao";
import { ArrowLeft, CircleCheck, TriangleAlert } from "lucide-react";
import type { DadoExtraido, ProcessamentoDocumento, ResultadoCalculo as Calculo, Documento, JornadaPersistida } from "../types";

type TipoCampo = "valor" | "data" | "competencia";
const valorBruto = (d?: DadoExtraido) => d ? d.valor_validado ?? d.valor_normalizado ?? d.valor_extraido ?? "" : "";
const ehNumero = (v: string) => v.trim() !== "" && Number.isFinite(Number(v));
const dataBR = (v: string) => /^\d{4}-\d{2}-\d{2}$/.test(v) ? v.split("-").reverse().join("/") : v;

/** Converte o texto digitado no card para o formato que o backend recebe. */
function paraValorBruto(texto: string, tipo?: TipoCampo): string {
  if (tipo === "valor") {
    let v = texto.replace(/[^\d.,-]/g, "");
    if (v.includes(",")) v = v.replace(/\./g, "").replace(",", ".");
    else if (/^\d{1,3}(\.\d{3})+$/.test(v)) v = v.replace(/\./g, "");
    const n = Number(v);
    if (!v || !Number.isFinite(n) || n < 0) throw new Error("Informe o valor da fatura no formato R$ 0,00.");
    return n.toFixed(2);
  }
  if (tipo === "data") {
    const m = texto.match(/^(\d{2})\/(\d{2})\/(\d{4})$/);
    if (m) return `${m[3]}-${m[2]}-${m[1]}`;
    if (/^\d{4}-\d{2}-\d{2}$/.test(texto)) return texto;
    throw new Error("Informe a data de vencimento no formato DD/MM/AAAA.");
  }
  if (tipo === "competencia") return parseCompetenciaDisplay(texto);
  return texto;
}

/** Selo do rodapé: soma dos itens lidos × valor total da fatura. */
function conferenciaValor(result: ProcessamentoDocumento) {
  const c = conferirValor(result);
  if (!c) return undefined;
  return c.confere
    ? { ok: true, texto: "Dados validados: valor extraído confere com o documento" }
    : { ok: false, texto: `Confira o valor: a soma dos itens lidos (${money(c.soma)}) difere do valor da fatura (${money(c.total)})` };
}

/** Popup exibido depois que a fatura entra na fila do Checker. */
function EnvioConcluidoPopup({ onClose }: { onClose: () => void }) {
  return (
    <dialog className="envio-popup" aria-labelledby="envio-popup-titulo"
      ref={el => { if (el && !el.open) el.showModal(); }}
      onCancel={e => { e.preventDefault(); onClose(); }}>
      <CircleCheck size={38} strokeWidth={1.5} aria-hidden="true" />
      <h2 id="envio-popup-titulo">Fatura enviada para validação</h2>
      <button className="primary" autoFocus onClick={onClose}>OK</button>
    </dialog>
  );
}

export function PaymentJourney() {
  const [params, setParams] = useSearchParams();
  const faturaUrl = Number(params.get("fatura"));
  const { session } = useAuth();
  const [restoreFailed, setRestoreFailed] = useState(false);
  const [restoreAttempt, setRestoreAttempt] = useState(0);
  const [restoring, setRestoring] = useState(true);
  const [associating, setAssociating] = useState(false);
  const [associationBusy, setAssociationBusy] = useState(false);
  const [associationError, setAssociationError] = useState("");
  const [opcoes, setOpcoes] = useState<OpcaoConcessionaria[]>([]);
  const [selected, setSelected] = useState(0);
  const [file, setFile] = useState<File>();
  const [doc, setDoc] = useState<Documento>();
  const [result, setResult] = useState<ProcessamentoDocumento>();
  const [calculo, setCalculo] = useState<Calculo>();
  const [busy, setBusy] = useState(false);
  const [sending, setSending] = useState(false);
  const [editingField, setEditingField] = useState(false);
  const [error, setError] = useState("");
  const [processingPhase, setProcessingPhase] = useState<ProcessingPhase>('uploading');
  const [processingAttempt, setProcessingAttempt] = useState(0);
  const [processingVisible, setProcessingVisible] = useState(false);
  const [processedResult, setProcessedResult] = useState<ProcessamentoDocumento>();
  // "Trocar arquivo": volta à etapa 1 sem descartar o resumo atual até chegar um novo arquivo.
  const [changingFile, setChangingFile] = useState(false);
  const [rascunhoSalvo, setRascunhoSalvo] = useState(false);
  const [envioConcluido, setEnvioConcluido] = useState(false);

  // Etapas: 1 = sem leitura (ou trocando o arquivo); 2 = resumo. journeyStep 3 = já confirmada,
  // falta calcular; 4 = calculada (enviada ao Checker — a jornada é encerrada e volta ao upload).
  const derivedStep = journeyStep(result?.extracao, calculo);
  const enviado = derivedStep >= 4;
  const encaminhada = derivedStep >= 3 && result?.extracao.historico_validacao_documental
    ?.some(h => h.evento === "ENVIADO_PARA_VALIDACAO");
  const step = !result || changingFile ? 1 : 2;

  const prefixos = session?.prefixos ?? [];
  const evidencia = result?.extracao.evidencias_validacao_documental;
  const prefixoVinculado = result?.extracao.id_prefixo_contexto;
  const prefixoSugerido = prefixos.find(p => p.id_prefixo === evidencia?.id_prefixo_sugerido);
  const selectedPrefix = prefixos.find(p => p.id_prefixo === prefixoVinculado) ?? prefixoSugerido;

  async function vincularPrefixo(id: number) {
    if (!result || !id) return;
    setBusy(true); setError("");
    try {
      aplicar(await api.confirmarJornada(result.documento.id_documento, {}, false, id));
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  }
  const restorePath = faturaUrl > 0 ? `/documentos/${faturaUrl}/jornada` : '/documentos/jornada/atual';
  function aplicar(j: JornadaPersistida) {
    setDoc(j.documento ?? undefined);
    setResult(j.processamento ?? undefined);
    setCalculo(j.calculo ?? undefined);
  }
  useEffect(() => {
    let active = true;
    const cached = cachedValue<JornadaPersistida>(restorePath);
    setRestoring(!cached); setRestoreFailed(false);
    aplicar(cached ?? { documento: null, processamento: null, calculo: null }); setFile(undefined);
    setProcessingVisible(false); setBusy(false); setSending(false); setError(''); setRascunhoSalvo(false);
    setAssociating(false); setAssociationError(''); setChangingFile(false);
    const carregar = faturaUrl > 0 ? api.jornadaDocumento(faturaUrl) : api.retomarJornada();
    carregar.then(j => {
      if (!active) return;
      // Jornada já enviada ao Checker: não há mais tela de confirmação; encerra e mostra o upload.
      if (j.documento && journeyStep(j.processamento?.extracao, j.calculo ?? undefined) >= 4) {
        aplicar({ documento: null, processamento: null, calculo: null });
        return;
      }
      aplicar(j);
    })
      .catch(e => { if (active) { setError(errorMessage(e)); setRestoreFailed(true); } })
      .finally(() => { if (active) setRestoring(false); });
    return () => { active = false; };
  }, [session?.usuario.id_usuario, restoreAttempt, faturaUrl, restorePath]);

  async function process(nextFile?: File) {
    // nextFile = arquivo recém-escolhido: força novo upload e nova leitura.
    const sourceFile = nextFile ?? file;
    const currentDoc = nextFile ? undefined : doc;
    if ((!sourceFile && !currentDoc) || busy) return;
    setRascunhoSalvo(false);
    setProcessingAttempt(attempt => attempt + 1);
    setProcessingPhase('uploading');
    setProcessingVisible(true);
    setProcessedResult(undefined);
    setError("");
    setBusy(true);
    try {
      const uploaded = currentDoc ?? (await api.uploadInicial(sourceFile!));
      setDoc(uploaded);
      setProcessingPhase('extracting');
      const response = await api.processarInteligente(uploaded.id_documento);
      setProcessingPhase('validating');
      setProcessedResult(response);
      setProcessingPhase('complete');
    } catch (e) {
      setError(errorMessage(e));
      setProcessingPhase('error');
      setBusy(false);
    }
  }
  function escolherArquivo(f?: File) {
    setError("");
    if (!f) return;
    setFile(f);
    void process(f);
  }
  function showProcessedSummary() {
    if (!processedResult) return;
    setResult(processedResult);
    setDoc(processedResult.documento);
    setCalculo(undefined);
    setProcessingVisible(false);
    setChangingFile(false);
    setBusy(false);
  }
  // Edição de um card: grava o valor corrigido (o original é preservado no backend).
  async function salvarCampo(id: number, texto: string, tipo?: TipoCampo): Promise<boolean> {
    if (!result) return false;
    setError("");
    let valor: string;
    try { valor = paraValorBruto(texto, tipo); } catch (e) { setError(errorMessage(e)); return false; }
    setBusy(true);
    try {
      aplicar(await api.confirmarJornada(result.documento.id_documento, { ["d" + id]: valor }, false));
      return true;
    } catch (e) { setError(errorMessage(e)); return false; } finally { setBusy(false); }
  }
  // "Confirmar e enviar ao Checker": confirma os dados (se ainda não confirmados) e calcula.
  async function enviarAoChecker() {
    if (!result || !selectedPrefix) return;
    const id = result.documento.id_documento;
    setBusy(true); setSending(true); setError("");
    try {
      const jornada = await api.confirmarJornada(id, {}, true, selectedPrefix.id_prefixo);
      if (journeyStep(jornada.processamento?.extracao, jornada.calculo ?? undefined) < 4) { aplicar(jornada); return; }
      // Enviada ao Checker: encerra a jornada visual, volta ao upload e avisa com o popup.
      if (faturaUrl) setParams({}, { replace: true });
      limparJornada();
      setEnvioConcluido(true);
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(false); setSending(false); }
  }
  async function salvarRascunho() {
    if (!result) return;
    setBusy(true); setError("");
    try {
      aplicar(await api.confirmarJornada(result.documento.id_documento, {}, false));
      setRascunhoSalvo(true);
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  }
  async function cancelarFatura() {
    if (!result || !window.confirm("Cancelar esta fatura? O documento será preservado no histórico.")) return;
    setBusy(true); setError("");
    try {
      await api.cancelarJornada(result.documento.id_documento);
      if (faturaUrl) setParams({}, { replace: true });
      limparJornada();
    } catch (e) { setError(errorMessage(e)); }
    finally { setBusy(false); }
  }
  async function openAssociation() {
    setAssociationError(''); setSelected(0); setOpcoes([]); setAssociating(true); setAssociationBusy(true);
    try { setOpcoes(await api.concessionariasElegiveis()); }
    catch { setAssociationError('Associação cadastral não disponível no ambiente DEMO. A leitura e o processamento podem continuar normalmente.'); }
    finally { setAssociationBusy(false); }
  }
  async function associate() {
    if (!result || !selected) return;
    setAssociationBusy(true); setAssociationError('');
    try {
      const extracao = await api.resolverConcessionaria(result.extracao.id_extracao, selected);
      invalidateResources([`/documentos/${result.documento.id_documento}/jornada`]);
      setResult({...result, extracao}); setAssociating(false);
    } catch (e) { setAssociationError(errorMessage(e)); } finally { setAssociationBusy(false); }
  }
  async function reset() {
    setBusy(true); setError('');
    try {
      if (doc) await api.novaFatura(doc.id_documento);
      if (faturaUrl) setParams({}, { replace: true });
    } catch (e) { setError(errorMessage(e)); setBusy(false); return; }
    setBusy(false);
    limparJornada();
  }
  function limparJornada() {
    setProcessingVisible(false); setProcessedResult(undefined);
    setFile(undefined);
    setDoc(undefined);
    setResult(undefined);
    setCalculo(undefined);
    setChangingFile(false);
    setRascunhoSalvo(false);
    setError("");
  }

  // Cards da etapa 2.
  const encontrar = (...nomes: string[]) => nomes.map(n => result?.campos_encontrados.find(c => c.campo_identificado === n)).find(Boolean);
  function campoEditavel(label: string, nomes: string[], tipo?: TipoCampo): ResumoCampo {
    const d = encontrar(...nomes);
    const raw = valorBruto(d);
    const exibido = tipo === "valor" && ehNumero(raw) ? money(raw) : raw;
    return {
      label, value: exibido || "Não informado",
      editValue: tipo === "data" ? dataBR(raw) : tipo === "competencia" ? formatCompetenciaDisplay(raw) : exibido,
      onSave: d ? v => salvarCampo(d.id_dado_extraido, v, tipo) : undefined,
    };
  }
  const informado = (v?: string) => v && v !== "Não informado" ? v : undefined;
  const agencia = (informado(valorBruto(encontrar("agencia"))) ?? selectedPrefix?.codigo_prefixo ?? "—").replace(/prefixo\s*/i, "");
  // Cidade/UF vêm da fatura; sem esses dados, o modo DEV usa Recife - PE.
  const cidade = informado(valorBruto(encontrar("municipio")));
  const uf = (informado(valorBruto(encontrar("uf"))))?.toUpperCase();
  const regiao = regiaoDaUf(uf);
  const unidade = [[cidade, uf].filter(Boolean).join(" - "), regiao].filter(Boolean).join(" · ") || selectedPrefix?.nome || "Não informado";
  const resumoCampos: ResumoCampo[] = [
    campoEditavel("Tipo da fatura", ["tipo_documento", "categoria", "tipo_servico"]),
    campoEditavel("Concessionária", ["concessionaria"]),
    campoEditavel("Valor da fatura", ["valor_total", "valor_original"], "valor"),
    campoEditavel("Data de vencimento", ["data_vencimento"], "data"),
    campoEditavel("Competência", ["competencia"], "competencia"),
    { label: "Prefixo / Agência", value: `${selectedPrefix?.codigo_prefixo ?? "—"} / ${agencia}` },
    { label: "Responsável", value: session?.usuario.nome ?? "Não informado" },
    { label: "Unidade", value: unidade },
    campoEditavel("Código de barras", ["codigo_barras"]),
  ];

  const extracao = result?.extracao;
  const conferencia = result ? conferenciaValor(result) : undefined;
  const pendencias = extracao?.pendencias ?? [];
  const pendenteConcessionaria = pendencias.some(p => p.tipo === "CORRESPONDENCIA_CONCESSIONARIA");
  const podeEnviar = !!prefixoVinculado && !!result && !!extracao && result.campos_encontrados.length > 0
    && (encaminhada ? !extracao.bloqueia_calculo : canSubmitReview(extracao));
  const historico = extracao?.historico_validacao_documental?.filter(h => ["ENVIADO_MAKER","REENVIADO","CORRIGIDO_MAKER","DECISAO_CHECKER"].includes(String(h.evento))) ?? [];
  const decisaoChecker = extracao?.historico_validacao_documental?.slice().reverse().find(h => h.evento === "DECISAO_CHECKER");

  return (
    <>
      <div className="page-title payment-title journey-title">
        <div>
          <span className="eyebrow">PAGAMENTOS</span>
          <h1>Pagamento de faturas</h1>
        </div>
        <button disabled={busy || restoring} onClick={() => void reset()}>Nova fatura</button>
      </div>
      <PaymentStepper step={step} reached={result ? 2 : 1} done={enviado && step === 2}
        onSelect={n => { if (busy || processingVisible) return; setError(""); setChangingFile(n === 1); }} />
      {restoring && <p role="status">Recuperando processamento…</p>}
      {restoreFailed && <button onClick={() => { invalidateResources([restorePath]); setRestoreAttempt(a => a + 1); }}>Tentar recuperar processamento</button>}
      {error && step === 1 && !processingVisible && <Alert variant="error">{error}</Alert>}

      {!restoring && !restoreFailed && step === 1 &&
        (processingVisible ? (
          <ProcessingState key={processingAttempt} phase={processingPhase} received={!!doc} error={error}
            onComplete={showProcessedSummary} onRetry={() => void process()}
            onBack={() => void reset()} />
        ) : (
          <section className="card upload-card">
            <div className="upload-heading"><span className="section-number">1</span><div><h2>Upload da fatura</h2><p>Envie uma imagem ou PDF para leitura automática dos dados</p></div></div>
            {doc && !result && !file ? (
              <>
                <p>Documento #{doc.id_documento} recuperado. Continue a leitura sem reenviar o arquivo.</p>
                <div className="actions">
                  <button disabled={busy} onClick={() => void reset()}>Escolher outro arquivo</button>
                  <button className="primary" disabled={busy} onClick={() => void process()}>Continuar leitura</button>
                </div>
              </>
            ) : <UploadArea onChange={escolherArquivo} />}
            {result && changingFile && (
              <div className="actions">
                <button className="journey-back" onClick={() => setChangingFile(false)}><ArrowLeft size={16} aria-hidden="true" /> Voltar ao resumo</button>
              </div>
            )}
          </section>
        ))}

      {step === 2 && result && extracao && (
        <>
          {historico.length > 0 && <details className="card"><summary>Histórico da revisão</summary>{historico.map((h,i)=><p key={i}>{String(h.data)} · {({ENVIADO_MAKER:"Enviado pelo Maker", REENVIADO:"Reenviado pelo Maker", CORRIGIDO_MAKER:"Corrigido pelo Maker", DECISAO_CHECKER:h.decisao === "aprovado" ? "Aprovado pelo Checker" : "Devolvido pelo Checker"} as Record<string,string>)[String(h.evento)]} · {String(h.usuario_nome ?? "")}{h.modo_apresentacao ? " (apresentação)" : ""} {String(h.motivo ?? "")} {String(h.observacao ?? "")}</p>)}</details>}
          {extracao.situacao_validacao === "rejeitada_checker" && <Alert variant="error"><strong>Devolvida pelo Checker</strong><p>Motivo: {String(decisaoChecker?.motivo ?? "")} — {String(decisaoChecker?.observacao ?? "")}</p><p>Corrija os dados abaixo e envie novamente ao Checker.</p></Alert>}

          <section className="card summary-card resumo-card">
            <div className="resumo-corpo">
              <div className="resumo-esquerda">
                <div className="upload-heading resumo-heading"><span className="section-number">2</span><div><h2>Resumo da fatura</h2><p>Confira os dados extraídos, edite o que for necessário e confirme o envio ao Checker</p></div></div>
                <label className="resumo-prefixo">Prefixo da fatura
                  <select aria-label="Prefixo da fatura" value={selectedPrefix?.id_prefixo ?? ""}
                    disabled={busy || editingField || encaminhada || !!result.documento.id_conta}
                    onChange={e => void vincularPrefixo(Number(e.target.value))}>
                    <option value="" disabled>Selecione um prefixo autorizado</option>
                    {prefixos.map(p => <option key={p.id_prefixo} value={p.id_prefixo}>{p.codigo_prefixo} — {p.nome}</option>)}
                  </select>
                </label>
                {!prefixoVinculado && prefixoSugerido && <button type="button" disabled={busy || editingField}
                  onClick={() => void vincularPrefixo(prefixoSugerido.id_prefixo)}>Confirmar prefixo sugerido</button>}
                {!prefixoVinculado && <p>{!prefixos.length ? "Você não possui prefixos autorizados para encaminhar esta fatura."
                  : prefixoSugerido ? "Prefixo sugerido pelo cadastro da unidade consumidora. Confira antes de enviar."
                  : evidencia?.identificacao_prefixo === "ambigua" ? "A leitura encontrou mais de uma concessionária possível. Confirme o prefixo."
                  : "Prefixo não identificado. Selecione o vínculo da fatura."}</p>}
                {result.campos_encontrados.length
                  ? <ResumoCampos campos={resumoCampos} busy={busy} onEditingChange={setEditingField} />
                  : <p>Nenhum campo extraído. Envie outro documento com dados legíveis.</p>}
                {pendencias.length > 0 && (
                  <details className="resumo-pendencias" open={extracao.bloqueia_calculo}>
                    <summary>Pendências e alertas — conferir ({pendencias.length})</summary>
                    <DocumentaryAlerts extracao={extracao} concessionaria={valorBruto(encontrar("concessionaria")) || undefined} />
                    {pendenteConcessionaria && <button type="button" disabled={busy} onClick={() => void openAssociation()}>Associar concessionária (opcional)</button>}
                  </details>
                )}
              </div>
              <DocumentViewer file={file} documentId={result.documento.id_documento} documentFormat={result.documento.formato} />
            </div>
            {error && !associating && <Alert variant="error">{error}</Alert>}
            {rascunhoSalvo && <Alert variant="info">Rascunho salvo.</Alert>}
            <div className="resumo-rodape">
              {conferencia && (
                <span className={`resumo-selo ${conferencia.ok ? "ok" : "alerta"}`} role="status">
                  {conferencia.ok ? <CircleCheck size={15} aria-hidden="true" /> : <TriangleAlert size={15} aria-hidden="true" />}
                  {conferencia.texto}
                </span>
              )}
              <div className="resumo-acoes">
                <button className="resumo-btn-secundario" disabled={busy} onClick={() => { setError(""); setChangingFile(true); }}>Trocar arquivo</button>
                <button className="resumo-btn-secundario" disabled={busy || editingField || enviado} onClick={() => void cancelarFatura()}>Cancelar fatura</button>
                <button className="resumo-btn-secundario" disabled={busy || editingField || enviado} onClick={() => void salvarRascunho()}>Salvar rascunho</button>
                <button className="primary" disabled={busy || editingField || !podeEnviar} onClick={() => void enviarAoChecker()}
                  title={editingField ? "Salve ou cancele a edição antes de enviar" : undefined}>
                  {sending ? "Enviando ao Checker…" : "Enviar para validação"}
                </button>
              </div>
            </div>
          </section>
        </>
      )}

      {envioConcluido && <EnvioConcluidoPopup onClose={() => setEnvioConcluido(false)} />}

      {associating && result && <AssociarConcessionariaModal
        nome={valorBruto(encontrar("concessionaria")) || undefined}
        opcoes={opcoes} selected={selected} busy={associationBusy} error={associationError} onSelect={setSelected}
        onClose={() => {setAssociating(false); setAssociationError('');}} onConfirm={() => void associate()} />}
    </>
  );
}
