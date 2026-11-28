// Seletor de filtro com menu próprio (lista com ✓ na opção escolhida e ícone opcional),
// no lugar do <select> nativo. Teclado: ↑/↓ navegam, Enter/Espaço escolhem, Esc fecha.
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { Check } from 'lucide-react';

export type OpcaoFiltro<T extends string> = { valor: T; rotulo: string; icone?: ReactNode };

export function FiltroSelect<T extends string>({ rotulo, valor, opcoes, onChange, icone }: {
  rotulo: string; valor: T; opcoes: OpcaoFiltro<T>[]; onChange: (valor: T) => void;
  /** Ícone opcional à esquerda do valor, dentro do botão. */
  icone?: ReactNode;
}) {
  const [aberto, setAberto] = useState(false);
  const raiz = useRef<HTMLDivElement>(null);
  const botao = useRef<HTMLButtonElement>(null);
  const itens = useRef<(HTMLLIElement | null)[]>([]);
  const id = useId();
  const atual = opcoes.find(o => o.valor === valor) ?? opcoes[0];

  useEffect(() => {
    if (!aberto) return;
    const fora = (e: MouseEvent) => { if (!raiz.current?.contains(e.target as Node)) setAberto(false); };
    document.addEventListener('mousedown', fora);
    itens.current[Math.max(0, opcoes.findIndex(o => o.valor === valor))]?.focus();
    return () => document.removeEventListener('mousedown', fora);
  }, [aberto, opcoes, valor]);

  function fechar(focarBotao = true) { setAberto(false); if (focarBotao) botao.current?.focus(); }
  function escolher(v: T) { onChange(v); fechar(); }
  function teclaLista(e: KeyboardEvent, i: number) {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const n = (i + (e.key === 'ArrowDown' ? 1 : -1) + opcoes.length) % opcoes.length;
      itens.current[n]?.focus();
    } else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); escolher(opcoes[i].valor); }
    else if (e.key === 'Escape') { e.preventDefault(); fechar(); }
    else if (e.key === 'Tab') fechar(false);
  }

  return (
    <div className="filtro" ref={raiz}>
      <span className="filtro-rotulo" id={`${id}-rotulo`}>{rotulo}</span>
      <button ref={botao} type="button" className={`filtro-botao${aberto ? ' is-open' : ''}`} aria-haspopup="listbox" aria-expanded={aberto}
        aria-labelledby={`${id}-rotulo ${id}-valor`} onClick={() => setAberto(a => !a)}
        onKeyDown={e => { if (e.key === 'ArrowDown') { e.preventDefault(); setAberto(true); } }}>
        {icone ? (
          <span className="filtro-valor">
            <span className="filtro-botao-icone" aria-hidden="true">{icone}</span>
            <span id={`${id}-valor`}>{atual?.rotulo}</span>
          </span>
        ) : <span id={`${id}-valor`}>{atual?.rotulo}</span>}
        <span className="filtro-seta" aria-hidden="true" />
      </button>
      {aberto && (
        <ul className="filtro-menu" role="listbox" aria-labelledby={`${id}-rotulo`}>
          {opcoes.map((o, i) => (
            <li key={o.valor} ref={el => { itens.current[i] = el; }} role="option" aria-selected={o.valor === valor} tabIndex={-1}
              className={o.valor === valor ? 'is-selected' : undefined} onClick={() => escolher(o.valor)} onKeyDown={e => teclaLista(e, i)}>
              {o.icone}<span>{o.rotulo}</span>
              {o.valor === valor && <Check className="filtro-check" size={15} aria-hidden="true" />}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
