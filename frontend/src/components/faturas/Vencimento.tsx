// Código da fatura (UF + número) e selo de vencimento, usados nas telas Faturas e Checker.
import { Calendar } from 'lucide-react';

const DIA = 86_400_000;

/** Código exibido: UF + número com 6 dígitos (ex.: PE000126). */
export const codigoFatura = (uf: string | null | undefined, id: number | string) =>
  `${(uf ?? '').trim().toUpperCase()}${String(id).padStart(6, '0')}`;

/** Vencimento (AAAA-MM-DD ou DD/MM/AAAA) como data local, sem deslocamento de fuso. */
export function dataVencimento(v?: string | null): Date | undefined {
  const iso = v?.match(/^(\d{4})-(\d{2})-(\d{2})/);
  const br = v?.match(/^(\d{2})\/(\d{2})\/(\d{4})$/);
  const [ano, mes, dia] = iso ? [iso[1], iso[2], iso[3]] : br ? [br[3], br[2], br[1]] : [];
  return ano ? new Date(Number(ano), Number(mes) - 1, Number(dia)) : undefined;
}

/** Até quantos dias o selo fica vermelho (urgente) e amarelo (atenção); depois, verde. */
export type LimitesVencimento = { urgente: number; atencao: number };
const LIMITES_PADRAO: LimitesVencimento = { urgente: 7, atencao: 15 };

/** Selo "Vence em N dias": vermelho até `urgente` dias (ou vencida), amarelo até `atencao`, verde depois.
 *  neutro: só a data, sem urgência (faturas já decididas). */
export function Vencimento({ data, neutro = false, limites = LIMITES_PADRAO }: { data?: Date; neutro?: boolean; limites?: LimitesVencimento }) {
  if (!data) return <span className="vencimento-vazio">—</span>;
  const dataTexto = data.toLocaleDateString('pt-BR');
  if (neutro) return <span className="vencimento vencimento--neutro"><Calendar size={15} aria-hidden="true" />{dataTexto}</span>;
  const hoje = new Date();
  hoje.setHours(0, 0, 0, 0);
  const dias = Math.round((data.getTime() - hoje.getTime()) / DIA);
  const texto = dias < 0 ? `Vencida há ${-dias} ${dias === -1 ? 'dia' : 'dias'}`
    : dias === 0 ? 'Vence hoje' : dias === 1 ? 'Vence amanhã' : `Vence em ${dias} dias`;
  const tom = dias <= limites.urgente ? 'urgente' : dias <= limites.atencao ? 'atencao' : 'ok';
  return (
    <span className={`vencimento vencimento--${tom}`} title={`Vencimento: ${dataTexto}`}>
      <Calendar size={15} aria-hidden="true" />{texto}
    </span>
  );
}
