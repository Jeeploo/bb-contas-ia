# Integração da demo pública do BB Contas IA

A interface da branch `origin/demo-publica` foi integrada às sessões, aos serviços e aos registros persistidos do BB Contas IA. A revisão usa a árvore de trabalho de `integracao-yasmin`, com a interface de Yasmin como referência. O índice preexistente ainda contém o recorte original da demo, inclusive arquivos que esta integração removeu na árvore de trabalho. Para revisar o resultado, use `git diff HEAD` junto com `git status --short`, que também lista os arquivos novos ainda sem rastreamento.

## Auditoria da branch

Foram comparados os 75 arquivos alterados entre `main` em `c2e0e5b` e `origin/demo-publica` em `d14221d`.

| Área | Mudança de Yasmin | Integração |
| --- | --- | --- |
| Entrada e navegação | Boas-vindas em `/inicio`, atalhos, busca global, acesso aos dois relatórios e rotas SPA para Vercel e Netlify | Acesso com cookie de sessão real, rotas e ações por perfil e seleção de prefixo ativo no cabeçalho |
| Pagamentos | Duas etapas visuais, leitura ao escolher um arquivo, resumo com edição em linha, mapa, visualizador com zoom, conferência e popup de envio | Upload, leitura, edição, validação e cálculo usam os endpoints existentes. O popup acompanha a confirmação do envio pela API |
| Faturas | Status, busca, filtros por período e ano, código com UF, tipo, prefixo, responsáveis e vencimento priorizado | A listagem usa os três estados persistidos e exibe separadamente o valor original e o calculado |
| Checker | Fila e histórico na mesma tela, filtros, detalhes expansíveis, visualização do documento, conferência, devolução com motivo e exportação CSV do histórico | Fila e decisões vêm da API, com histórico por rodada, formato do documento e atualizações após as decisões |
| Relatórios | Hub com imagens, filtros em cascata, KPIs, gráficos Recharts, tabela de consumo e seções de relatório inicialmente marcadas como em construção | As opções, os valores e as agregações vêm da API. As seções de ranking, status, inconsistências, eficiência e comparativo exibem medidas persistidas |
| Notificações | Sino com contador, filtro de não lidas, ações de leitura e atalhos | O sino mostra eventos da jornada. As leituras persistem por usuário e prefixo. O atalho de correção abre o documento indicado |
| Build | Configuração `.env.demo`, build dedicado e regras de hospedagem SPA | Ambos os builds usam a API configurada em `VITE_API_URL`. O build exige uma origem válida |

A base já incluía login, sessão revogável, vínculos operacionais, upload, leitura por IA, validação determinística, cálculo contextual, alçadas, decisões, correção com a extração salva, armazenamento de arquivos e relatório de aprovadas. A estratégia visual original de várias etapas foi condensada em um resumo e um botão de confirmação. O cálculo e o encaminhamento ao Checker continuam sujeitos às mesmas verificações de domínio.

## API e persistência

| Endpoint em `/api/v1` | Contrato integrado |
| --- | --- |
| `GET /faturas` | Pendentes, devolvidas ou em revisão e aprovadas do prefixo ativo. Retorna status, competência, UF, vencimento, responsáveis, datas, valor original, valor calculado e consumo |
| `GET /documentos/jornada/checker` e `GET /documentos/jornada/checker/historico` | Fila e decisões por rodada, restritas ao Checker do prefixo. O histórico usa o retrato gravado na decisão |
| `GET /documentos/{id}/arquivo` | Visualização de PDF ou imagem pelo endpoint autenticado existente |
| `POST /documentos/{id}/confirmar-jornada`, `/calcular-demo` e `/decisao-checker` | Reutilizam validação, cálculo, decisão, alçada e controle de autoria. O reenvio usa a extração já persistida |
| `GET /relatorios/financeiros`, `GET /relatorios/consumo` e respectivos `/filtros` | Consultam vínculos autorizados, competências e hierarquia cadastral. Aplicam filtros por local e período. Aceitam `id_prefixo` explícito quando autorizado. O resumo anterior permanece disponível |
| `GET /notificacoes`, `PATCH /notificacoes/{id}/lida`, `POST /notificacoes/marcar-lidas` | Eventos de fila, decisões, alertas de vencimento e leitura individual |

O financeiro soma valores calculados de faturas aprovadas. O comparativo apresenta também o valor original. Os indicadores de status incluem pendências e devoluções. Eficiência mede o intervalo do primeiro envio registrado até a aprovação. Os períodos são aplicados por competência mensal. Consumo soma apenas faturas aprovadas, com energia em kWh e água em m³. Os relatórios podem abranger os prefixos ativos vinculados ao usuário. Faturas, Checker e o sino seguem o prefixo ativo da sessão.

A migration aditiva `a94c807e10d3` adiciona os vínculos opcionais `prefixos.id_superintendencia` e `prefixos.id_diretoria`, ambos com chave estrangeira, e a tabela `notificacoes_lidas`, com chave composta por usuário, prefixo e evento. Registros anteriores podem ter hierarquia vazia. As faturas, cálculos e decisões continuam nas estruturas existentes. As migrations anteriores foram preservadas.

## Mocks removidos

Foram removidos `frontend/src/api/devJourneyMock.ts`, `frontend/src/auth/devBypass.ts`, `frontend/src/config/devBypass.ts` e os mocks de consumo, relatórios e notificações. As variáveis `VITE_DEMO_ABERTA` e `VITE_DEV_BYPASS_LOGIN` deixaram de ter uso. O frontend publicado depende da sessão e da API real, inclusive para a visualização dos documentos e a leitura das notificações.

## Seed de revisão local

O seed cria 28 faturas fictícias de água e energia entre maio e outubro de 2026, dois prefixos operacionais, unidades consumidoras, hierarquia de superintendências e diretorias, cinco perfis de acesso, regras de cálculo e alçadas demonstrativas. As aprovações e devoluções passam pelos serviços da jornada com usuários distintos, vínculo ativo e alçada real no banco de teste. As imagens são geradas para a demonstração e identificadas como faturas fictícias sem validade para pagamento.

Com PostgreSQL local em execução, crie um banco dedicado vazio cujo nome termine em `_demo` e execute no diretório `backend`.

```bash
export APP_ENV=test
export DEMO_MODE=true
export DATABASE_URL=postgresql://localhost/bb_yasmin_demo
export DOCUMENT_STORAGE_PROVIDER=local
export DOCUMENT_STORAGE_PATH=/tmp/bb-yasmin-documentos

.venv/bin/alembic upgrade head
.venv/bin/python scripts/seed_publicacao_demo.py \
  --ambiente-demo \
  --arquivo-acessos /tmp/bb-yasmin-acessos.json
```

Use a mesma URL, o mesmo storage e o mesmo arquivo de acessos nas reexecuções. O seed gera senhas e códigos fictícios aleatórios e grava o arquivo de acesso com permissão `0600`. A reexecução preserva os registros e as credenciais existentes. A transação abrange os registros cadastrais, as faturas e as decisões. O seed é manual. Um PostgreSQL remoto exige host e banco explícitos em `--confirmar-remoto`, TLS com `sslmode=verify-full` e `BB_SEED_REMOTO_DEDICADO=true`. Hosts Neon são recusados pelo script.

## Validação

- Suíte backend com 392 testes aprovados. Execute em `backend` com `APP_ENV=test DATABASE_URL=sqlite:// DEMO_MODE=false .venv/bin/python -m unittest discover -s tests`.
- Suíte frontend com 29 testes, incluindo os novos contratos visuais do Checker e dos relatórios.
- Lint, verificação TypeScript e builds padrão e demo.
- Migração e seed executados em PostgreSQL local isolado. A segunda execução do seed produziu zero novas faturas. A conferência por API confirmou valores originais e calculados, consumo separado por tipo, hierarquia e escopo. O banco de teste continha zero ordens de pagamento.
- Chromium com API e banco reais. O roteiro cobre login, sessão, navegação, relatórios, filtros, recarga, visualização de documento, devolução com motivo, notificação, edição pelo Maker, reenvio, aprovação, histórico e isolamento por prefixo. O roteiro altera uma fatura pendente e deve ser executado em um banco de teste com seed recém-aplicado.
- Verificação de espaços em branco com `git diff --check` e `git diff HEAD --check`.

Para reproduzir os testes de frontend, execute `npm test`, `npm run lint`, `npm run build` e `npm run build:demo` em `frontend`. Configure `VITE_API_URL` para o build. Para o roteiro Chromium, sirva o bundle com `npm run preview` e use `frontend/review/integracao-yasmin.cjs` com `TEST_FRONTEND_URL`, `TEST_API_URL` e `TEST_DEMO_ACCESS_FILE`. Se o Playwright estiver instalado fora do projeto, aponte `PLAYWRIGHT_MODULE` para o módulo. `CHROMIUM_PATH` pode apontar para um Chromium já instalado.

## Pontos para revisão antes de publicar

- Para leitura de novos uploads no ambiente publicado, configure o provedor de IA e o storage persistente. A suíte backend valida upload e leitura com um adaptador de teste. A validação local em Chromium usou faturas fictícias persistidas e chaves externas de IA desativadas.
- A hospedagem precisa de `VITE_API_URL` apontando para a origem HTTPS da API. Configure a origem exata do frontend no backend e valide os cookies no domínio final. Com frontend e API em sites distintos, a sessão também depende das regras de cookies de terceiros do navegador.
- O sino usa notificações de fila, devolução, aprovação e vencimento de faturas em aberto. Os avisos genéricos de sistema da demonstração foram retirados. As datas e os selos de vencimento das tabelas usam as faturas persistidas.
- A revisão pode selecionar a hierarquia disponível em cada prefixo. Cadastros legados sem superintendência ou diretoria deixam esses campos vazios.
- O Vite sinalizou o tamanho do bundle principal, de cerca de 804 kB minificados (235 kB em gzip).
- A operação foi local. Nenhum commit, push, deploy ou seed no Neon foi executado.
