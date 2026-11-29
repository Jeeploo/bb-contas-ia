// Avisa o menu lateral (contador do Checker) que a fila mudou: envio pelo Maker ou decisão do Checker.
const EVENTO = 'checker:fila-atualizada';
export function avisarFilaChecker() { window.dispatchEvent(new Event(EVENTO)); }
export function ouvirFilaChecker(callback: () => void) {
  window.addEventListener(EVENTO, callback);
  return () => window.removeEventListener(EVENTO, callback);
}
