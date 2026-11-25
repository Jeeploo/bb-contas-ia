import type { CSSProperties, KeyboardEvent } from "react";

const ETAPAS = ["Upload da fatura", "Resumo da fatura"];

/** step = etapa exibida; reached = etapa mais avançada já alcançada (clicáveis: 1..reached);
 *  done = jornada concluída (fatura enviada ao Checker): todas as etapas aparecem concluídas. */
export function PaymentStepper({ step, reached = step, done = false, onSelect }: { step: number; reached?: number; done?: boolean; onSelect?: (step: number) => void }) {
  const furthest = Math.max(step, reached);
  const total = ETAPAS.length;
  const progress = done ? 1 : Math.min(Math.max(furthest - 1, 0), total - 1) / (total - 1);
  return (
    <ol className="stepper" aria-label="Etapas do pagamento" style={{ "--stepper-progress": progress, "--stepper-count": total } as CSSProperties}>
      {ETAPAS.map((label, i) => {
        const n = i + 1;
        const complete = done || (n !== step && n <= furthest);
        const clickable = !done && !!onSelect && n <= furthest;
        const select = () => { if (clickable && n !== step) onSelect?.(n); };
        return (
          <li
            key={label}
            className={[!done && n === step ? "active" : complete ? "complete" : "", clickable ? "clickable" : ""].filter(Boolean).join(" ")}
            aria-current={n === step ? "step" : undefined}
            role={clickable ? "button" : undefined}
            tabIndex={clickable ? 0 : undefined}
            aria-label={clickable ? `Ir para a etapa ${n}: ${label}` : undefined}
            onClick={select}
            onKeyDown={(e: KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(); } }}
          >
            <span>{complete ? "✓" : n}</span>
            {label}
          </li>
        );
      })}
    </ol>
  );
}
