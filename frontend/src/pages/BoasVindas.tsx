import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import { perfilChecker, perfilMaker } from '../auth/perfil';

/** Primeira tela depois do login: saudação e atalhos para começar. */
export function BoasVindas() {
  const { session } = useAuth();
  const nome = session?.usuario.nome.split(' ')[0] ?? '';
  const checker = perfilChecker(session?.usuario);
  return (
    <section className="card boas-vindas" aria-labelledby="boas-vindas-titulo">
      <img className="boas-vindas-simbolo" src="/assets/bb-symbol.png" alt="" />
      <h1 id="boas-vindas-titulo">Boas-vindas{nome ? `, ${nome}` : ''}!</h1>
      <p>Aqui você envia, confere e acompanha as faturas de água e energia da sua agência.</p>
      <div className="boas-vindas-acoes">
        {checker
          && <Link className="button primary" to="/aprovacoes">Conferir faturas <ArrowRight size={16} aria-hidden="true" /></Link>}
        {perfilMaker(session?.usuario) && <Link className="button primary" to="/pagamentos">Enviar uma fatura <ArrowRight size={16} aria-hidden="true" /></Link>}
        <Link className="button" to="/faturas">Ver faturas</Link>
      </div>
    </section>
  );
}
