-- Aplicar somente após revisão e autorização para atualizar os perfis DEMO.
BEGIN;

UPDATE usuarios
SET funcao = 'maker checker'
WHERE matricula IN ('DEMO-barbara', 'DEMO-fernanda', 'DEMO-marcos', 'DEMO-pedro', 'DEMO-rafael')
  AND lower(trim(funcao)) = 'checker'
RETURNING matricula, cargo, funcao;

COMMIT;
