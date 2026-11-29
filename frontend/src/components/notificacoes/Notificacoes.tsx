// Sino do header + painel de notificações.
// Abre/fecha no sino; fecha ao clicar fora ou com Esc. O painel fica logo abaixo do sino,
// alinhado à esquerda dele (deslocado só o necessário para não sair da tela). O painel é
// renderizado no <body> (portal): o header cria uma camada de empilhamento própria e o
// conteúdo da página ficaria por cima dele.
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ComponentType } from 'react';
import { createPortal } from 'react-dom';
import { useLocation, useNavigate } from 'react-router-dom';
import { Bell, CircleCheck, Clock, FileSearch, Undo2 } from 'lucide-react';
import { useAuth } from '../../auth/AuthContext';
import { perfilChecker } from '../../auth/perfil';
import {
  destinoDaNotificacao, listarNotificacoes, marcarComoLida, marcarTodasComoLidas,
  type Notificacao, type TipoNotificacao,
} from '../../services/notificacoesService';
import { ouvirFilaChecker } from '../../utils/checkerEventos';
import { errorMessage } from '../../api/client';
import './notificacoes.css';

const LARGURA = 470, MARGEM = 16, DIA = 86_400_000;

const ICONE: Record<TipoNotificacao, ComponentType<{ size?: number; strokeWidth?: number; 'aria-hidden'?: boolean }>> = {
  devolvida: Undo2, autorizada: CircleCheck, vencimento: Clock, sistema: Bell, conferir: FileSearch,
};
const ACAO: Partial<Record<TipoNotificacao, string>> = { devolvida: 'Corrigir', conferir: 'Analisar' };

const inicioDoDia = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
const ehHoje = (iso: string, agora: Date) => inicioDoDia(new Date(iso)) === inicioDoDia(agora);

/** "agora", "5 min", "2 h", "ontem", "3 dias". */
function tempoAbreviado(iso: string, agora: Date) {
  const d = new Date(iso);
  const min = Math.floor((agora.getTime() - d.getTime()) / 60_000);
  if (min < 1) return 'agora';
  if (ehHoje(iso, agora)) return min < 60 ? `${min} min` : `${Math.floor(min / 60)} h`;
  const dias = Math.round((inicioDoDia(agora) - inicioDoDia(d)) / DIA);
  return dias <= 1 ? 'ontem' : `${dias} dias`;
}

function Item({ n, agora, onAbrir }: { n: Notificacao; agora: Date; onAbrir: (n: Notificacao) => void }) {
  const Icone = ICONE[n.tipo];
  const acao = ACAO[n.tipo];
  return (
    <li className={`notif-item${n.lida ? '' : ' is-nao-lida'}`}>
      <span className={`notif-icone notif-icone--${n.tipo}`}><Icone size={21} strokeWidth={2} aria-hidden={true} /></span>
      {/* Botão "esticado": o card inteiro abre a fatura; "Corrigir"/"Analisar" ficam por cima. */}
      <button type="button" className="notif-abrir" onClick={() => onAbrir(n)}>
        <strong className="notif-titulo">{n.titulo}</strong>
        <span className="notif-detalhe">{n.detalhe}</span>
        {!n.lida && <span className="sr-only"> (não lida)</span>}
      </button>
      <span className="notif-meta">
        <time dateTime={n.criadaEm}>{tempoAbreviado(n.criadaEm, agora)}</time>
        {!n.lida && <span className="notif-ponto" aria-hidden="true" />}
      </span>
      {acao && <button type="button" className="notif-acao" onClick={() => onAbrir(n)}>{acao}</button>}
    </li>
  );
}

export function Notificacoes() {
  const { session } = useAuth();
  const { pathname } = useLocation();
  const [erro, setErro] = useState("");
  const navigate = useNavigate();
  const [aberto, setAberto] = useState(false);
  const [lista, setLista] = useState<Notificacao[]>([]);
  const [filtro, setFiltro] = useState<'todas' | 'naoLidas'>('todas');
  const [pos, setPos] = useState({ top: 0, left: 0, width: LARGURA });
  const raiz = useRef<HTMLDivElement>(null);
  const sino = useRef<HTMLButtonElement>(null);
  const painel = useRef<HTMLDivElement>(null);

  const carregar = useCallback(() => listarNotificacoes().then(dados => { setLista(dados); setErro(""); }).catch(e => setErro(errorMessage(e))), []);
  useEffect(() => { void carregar(); }, [carregar, pathname, session?.id_prefixo_ativo]);
  useEffect(() => ouvirFilaChecker(() => { void carregar(); }), [carregar]);

  const posicionar = useCallback(() => {
    const r = sino.current?.getBoundingClientRect();
    if (!r) return;
    const width = Math.min(LARGURA, window.innerWidth - 2 * MARGEM);
    setPos({ top: r.bottom + 10, left: Math.max(MARGEM, Math.min(r.left, window.innerWidth - MARGEM - width)), width });
  }, []);
  useLayoutEffect(() => {
    if (!aberto) return;
    posicionar();
    window.addEventListener('resize', posicionar);
    window.addEventListener('scroll', posicionar, true);
    return () => { window.removeEventListener('resize', posicionar); window.removeEventListener('scroll', posicionar, true); };
  }, [aberto, posicionar]);

  useEffect(() => {
    if (!aberto) return;
    painel.current?.focus();
    const fora = (e: MouseEvent) => {
      const alvo = e.target as Node;
      if (!raiz.current?.contains(alvo) && !painel.current?.contains(alvo)) setAberto(false);
    };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') { setAberto(false); sino.current?.focus(); } };
    document.addEventListener('mousedown', fora);
    document.addEventListener('keydown', esc);
    return () => { document.removeEventListener('mousedown', fora); document.removeEventListener('keydown', esc); };
  }, [aberto]);

  async function abrir(n: Notificacao) {
    try {
      if (!n.lida) await marcarComoLida(n.id);
      await carregar();
      setAberto(false);
      navigate(destinoDaNotificacao(n));
    } catch (e) { setErro(errorMessage(e)); }
  }
  async function marcarTodas() {
    try {
      await marcarTodasComoLidas();
      await carregar();
    } catch (e) { setErro(errorMessage(e)); }
  }

  const naoLidas = lista.filter(n => !n.lida).length;
  const visiveis = filtro === 'naoLidas' ? lista.filter(n => !n.lida) : lista;
  const agora = new Date();
  const grupos = [
    { titulo: 'Hoje', itens: visiveis.filter(n => ehHoje(n.criadaEm, agora)) },
    { titulo: 'Anteriores', itens: visiveis.filter(n => !ehHoje(n.criadaEm, agora)) },
  ].filter(g => g.itens.length);

  return (
    <div className="notif" ref={raiz}>
      <button ref={sino} type="button" className={`header-icon notif-sino${aberto ? ' is-open' : ''}`}
        aria-label={naoLidas ? `Notificações: ${naoLidas} não lidas` : 'Notificações'} aria-haspopup="dialog" aria-expanded={aberto}
        onClick={() => { if (!aberto) void carregar(); setAberto(a => !a); }}>
        <Bell size={22} aria-hidden="true" />
        {naoLidas > 0 && <span className="notif-contador" aria-hidden="true">{naoLidas > 99 ? '99+' : naoLidas}</span>}
      </button>

      {aberto && createPortal(
        <div ref={painel} className="notif-painel" role="dialog" aria-label="Notificações" tabIndex={-1}
          style={{ top: pos.top, left: pos.left, width: pos.width, maxHeight: `calc(100vh - ${pos.top + MARGEM}px)` }}>
          <div className="notif-cabecalho">
            <h2>Notificações</h2>{erro && <p role="alert">{erro}</p>}
            <button type="button" className="notif-link" disabled={!naoLidas} onClick={() => void marcarTodas()}>Marcar como lidas</button>
          </div>
          <div className="notif-filtros" role="group" aria-label="Filtrar notificações">
            <button type="button" className={`notif-pilula${filtro === 'todas' ? ' is-active' : ''}`} aria-pressed={filtro === 'todas'} onClick={() => setFiltro('todas')}>Todas</button>
            <button type="button" className={`notif-pilula${filtro === 'naoLidas' ? ' is-active' : ''}`} aria-pressed={filtro === 'naoLidas'} onClick={() => setFiltro('naoLidas')}>
              Não lidas {naoLidas > 0 && <span className="notif-pilula-contador">{naoLidas}</span>}
            </button>
          </div>
          <div className="notif-lista">
            {grupos.map(g => (
              <section key={g.titulo} aria-label={g.titulo}>
                <h3 className="notif-grupo">{g.titulo}</h3>
                <ul className="notif-itens">{g.itens.map(n => <Item key={n.id} n={n} agora={agora} onAbrir={n => void abrir(n)} />)}</ul>
              </section>
            ))}
            {!grupos.length && <p className="notif-vazio">{filtro === 'naoLidas' ? 'Nenhuma notificação não lida.' : 'Nenhuma notificação.'}</p>}
          </div>
          <div className="notif-rodape">
            <button type="button" className="notif-link" onClick={() => { setAberto(false); navigate(perfilChecker(session?.usuario.funcao) ? '/aprovacoes' : '/faturas'); }}>Ver todas</button>
          </div>
        </div>,
        document.body,
      )}
    </div>
  );
}
