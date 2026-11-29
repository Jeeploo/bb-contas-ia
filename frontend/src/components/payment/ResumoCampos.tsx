// Grade de campos da etapa 2 ("Resumo da fatura"): ícone, rótulo/valor e edição no próprio card.
import { useState, type ReactNode } from 'react';
import { Barcode, Building2, CalendarDays, CalendarRange, Check, CircleDollarSign, Droplet, Landmark, MapPin, Pencil, UserRound, X, Zap } from 'lucide-react';
import { formatCompetenciaDisplay } from '../../utils/competencia';

/** onSave ausente = campo somente leitura (sem lápis). editValue = texto inicial do campo de edição. */
export type ResumoCampo = { label: string; value: string; editValue?: string; onSave?: (value: string) => Promise<boolean> };

const tipoTexto = (v: string) => ({ CONTA_ENERGIA: 'Energia', ENERGIA: 'Energia', CONTA_AGUA: 'Água', AGUA: 'Água', OUTRO: 'Outro' } as Record<string, string>)[v] ?? v;
const isAgua = (v: string) => /[aá]gua|saneamento/i.test(v);

function icone(label: string, value: string): ReactNode {
  const p = { size: 20, 'aria-hidden': true } as const;
  switch (label) {
    case 'Tipo da fatura': return isAgua(value) ? <Droplet {...p} /> : <Zap {...p} />;
    case 'Valor da fatura': return <CircleDollarSign {...p} />;
    case 'Data de vencimento': return <CalendarDays {...p} />;
    case 'Competência': return <CalendarRange {...p} />;
    case 'Prefixo / Agência': return <Landmark {...p} />;
    case 'Unidade': return <MapPin {...p} />;
    case 'Concessionária': return <Building2 {...p} />;
    case 'Responsável': return <UserRound {...p} />;
    default: return <Barcode {...p} />;
  }
}

function formatar(label: string, value: string) {
  if (label === 'Data de vencimento' && /^\d{4}-\d{2}-\d{2}$/.test(value)) return value.split('-').reverse().join('/');
  if (label === 'Competência') return formatCompetenciaDisplay(value);
  if (label === 'Tipo da fatura') { const t = tipoTexto(value); return isAgua(t) ? 'Água' : /energia/i.test(t) ? 'Energia' : t; }
  return value;
}

export function ResumoCampos({ campos, busy = false, readOnly = false, onEditingChange }: {
  campos: ResumoCampo[]; busy?: boolean; readOnly?: boolean; onEditingChange?: (editing: boolean) => void;
}) {
  const [editando, setEditandoState] = useState<string>();
  const [rascunho, setRascunho] = useState('');
  function setEditando(label?: string) { setEditandoState(label); onEditingChange?.(label !== undefined); }
  function iniciar(c: ResumoCampo) { setEditando(c.label); setRascunho(c.editValue ?? formatar(c.label, c.value)); }
  async function salvar(c: ResumoCampo) {
    if (busy || !c.onSave) return;
    if (await c.onSave(rascunho.trim())) setEditando(undefined);
  }
  return (
    <div className="resumo-campos">
      {campos.map(c => {
        const ativo = editando === c.label && !readOnly;
        return (
          <div key={c.label} className={`resumo-campo${c.label === 'Código de barras' ? ' resumo-campo-largo' : ''}${ativo ? ' is-editing' : ''}`}>
            <span className="resumo-campo-icone">{icone(c.label, c.value)}</span>
            {ativo ? (
              <form className="resumo-campo-form" onSubmit={e => { e.preventDefault(); void salvar(c); }}>
                <label className="resumo-campo-texto">
                  <span>{c.label}</span>
                  <input autoFocus value={rascunho} disabled={busy} aria-label={c.label}
                    onChange={e => setRascunho(e.target.value)}
                    onKeyDown={e => { if (e.key === 'Escape') { e.preventDefault(); setEditando(undefined); } }} />
                </label>
                <button type="submit" className="resumo-campo-salvar" disabled={busy || !rascunho.trim()} aria-label={`Salvar ${c.label}`} title="Salvar">
                  <Check size={15} aria-hidden="true" />
                </button>
                <button type="button" className="resumo-campo-cancelar" disabled={busy} onClick={() => setEditando(undefined)} aria-label="Cancelar edição" title="Cancelar">
                  <X size={15} aria-hidden="true" />
                </button>
              </form>
            ) : (
              <>
                <div className="resumo-campo-texto">
                  <span>{c.label}</span>
                  <strong title={c.value}>{formatar(c.label, c.value)}</strong>
                </div>
                {c.onSave && !readOnly && (
                  <button type="button" className="resumo-campo-editar" onClick={() => iniciar(c)} disabled={busy || editando !== undefined}
                    aria-label={`Editar ${c.label}`} title={`Editar ${c.label}`}>
                    <Pencil size={14} aria-hidden="true" />
                  </button>
                )}
              </>
            )}
          </div>
        );
      })}
    </div>
  );
}
