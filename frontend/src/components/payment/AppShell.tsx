import { useEffect, useState } from "react";
import { perfilChecker } from "../../auth/perfil";
import { useAuth } from "../../auth/AuthContext";
import { api } from "../../api";
import { errorMessage } from "../../api/client";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { Settings, Search, FileText, CreditCard, BarChart3, ChevronDown, ShieldCheck } from "lucide-react";
import { Notificacoes } from "../notificacoes/Notificacoes";
import { sortCheckerQueue } from "./CheckerQueue";
import { ouvirFilaChecker } from "../../utils/checkerEventos";

/** Quantidade de faturas aguardando o Checker (atualiza ao navegar e quando a fila muda). */
function usePendenciasChecker() {
  const { session } = useAuth();
  const checker = perfilChecker(session?.usuario.funcao);
  const { pathname } = useLocation();
  const [total, setTotal] = useState(0);
  const [versao, setVersao] = useState(0);
  useEffect(() => ouvirFilaChecker(() => setVersao(v => v + 1)), []);
  useEffect(() => {
    if (!session?.id_prefixo_ativo || !checker) { setTotal(0); return; }
    let ativo = true;
    api.filaChecker().then(f => { if (ativo) setTotal(sortCheckerQueue(f).length); }).catch(() => { /* contador é opcional */ });
    return () => { ativo = false; };
  }, [session?.id_prefixo_ativo, session?.usuario.id_usuario, pathname, versao, checker]);
  return total;
}

export function Sidebar() {
  const pendencias = usePendenciasChecker();
  const { session } = useAuth();
  return (
    <aside className="sidebar">
      <div className="brand">
        <img src="/assets/bb-symbol.png" alt="" />
        <strong>Banco do Brasil</strong>
      </div>
      <p>Gestão</p>
      <nav aria-label="Navegação principal">
        {[
          { to: "/faturas", label: "Faturas", Icon: FileText },
          { to: "/pagamentos", label: "Pagamentos", Icon: CreditCard },
          { to: "/aprovacoes", label: "Checker", Icon: ShieldCheck },
          { to: "/relatorios", label: "Relatórios", Icon: BarChart3 },
        ].filter(({ to }) => to === "/aprovacoes" ? perfilChecker(session?.usuario.funcao) : to !== "/pagamentos" || !perfilChecker(session?.usuario.funcao)).map(({ to, label, Icon }) => (
          <NavLink key={to} to={to}>
            <Icon size={18} />{label}
            {to === "/aprovacoes" && pendencias > 0 && <span className="nav-badge" aria-label={`${pendencias} pendentes`}>{pendencias}</span>}
          </NavLink>
        ))}
      </nav>
    </aside>
  );
}

export function Topbar() {
  const navigate = useNavigate();
  const { session, logout, selectPrefix, changingPrefix } = useAuth();
  const [error, setError] = useState("");
  const prefix = session?.prefixos.find(p=>p.id_prefixo === session.id_prefixo_ativo);
  async function signOut() {
    try { await logout(); navigate('/', {replace:true}); }
    catch(e) { setError(errorMessage(e)); }
  }
  return (
    <header className="topbar">
      <div className="topbar-banner" aria-hidden="true" />
      <div className="header-main">
        <label className="header-search">
          <Search size={18} aria-hidden="true" />
          <input
            aria-label="Pesquisar faturas"
            placeholder="Pesquisar faturas"
            onKeyDown={e => {
              if (e.key === "Enter" && e.currentTarget.value.trim()) {
                navigate("/faturas?busca=" + encodeURIComponent(e.currentTarget.value));
              }
            }}
          />
        </label>
        <div className="greeting">
          <strong>Olá, {session?.usuario.nome}!</strong>
          <span>Ambiente demonstrativo · Valores e consumos fictícios.</span>
        </div>
      </div>
      <div className="header-tools">
        <Notificacoes />
        <span className="header-icon" role="img" aria-label="Configurações demonstrativas" title="Configurações demonstrativas"><Settings size={22} /></span>
        <div className="profile">
          <img className="avatar" src="/assets/avatar-demo.png" alt="Perfil DEMO" />
          <div className="profile-details"><strong>{session?.usuario.nome}</strong><small>{session?.usuario.cargo ?? session?.usuario.funcao}</small><small>{prefix ? `Prefixo ${prefix.codigo_prefixo}` : "Selecione uma unidade"}</small></div>
          {session && session.prefixos.length > 1
            ? <select aria-label="Prefixo ativo" value={session.id_prefixo_ativo ?? ''} disabled={changingPrefix}
                onChange={e => { setError(""); void selectPrefix(Number(e.target.value)).catch(e => setError(errorMessage(e))); }}>
                <option value="" disabled>Selecione uma unidade</option>
                {session.prefixos.map(p => <option key={p.id_prefixo} value={p.id_prefixo}>{p.codigo_prefixo}</option>)}
              </select>
            : <ChevronDown className="profile-chevron" size={15} aria-hidden="true" />}
        </div>
        <button onClick={() => void signOut()}>Sair</button>
        {error && <p role="alert">{error}</p>}
      </div>
    </header>
  );
}

export function AppShell() {
  const { session } = useAuth();
  return <div className="app-shell"><Sidebar /><div className="workspace"><Topbar key={session?.id_prefixo_ativo} /><main><Outlet key={session?.id_prefixo_ativo} /></main></div></div>;
}
