# Manual de instalação e operação no Windows 11 (Python 3.12)

AI Trading Research Lab v10.0.0. **Somente pesquisa e simulação.** Não há código de ordens reais, chaves de
corretora, carteiras ou movimentação de fundos (ADR-001, teste estático em `tests/test_structure.py`). Aprovação
nos quatro gates é apenas autorização para avaliação prospectiva em paper trading, nunca garantia de
rentabilidade. Significância estatística não é garantia de rentabilidade.

## 1. O que vem no pacote

| Item | Onde |
|---|---|
| Código completo (fases 0–8, correções da auditoria, Research Run 001, programa de 7 dias, Live Trading Desk) | `src/`, `dashboard/`, `scripts/`, `tests/` |
| Instalação | `setup_windows.bat` |
| Dashboard | `iniciar_dashboard.bat` |
| **Live Trading Desk** (Hyperliquid, execução simulada) | `iniciar_live_desk.bat` / `parar_live_desk.bat` · guia: `docs/LIVE_DESK_OPERACAO.md` |
| Pesquisa autônoma (programa de 7 dias, sem custo de API) | `iniciar_pesquisa.bat` |
| Interrupção das pesquisas | `parar_pesquisa.bat` |
| Agendamento diário (Agendador de Tarefas) | `agendar_pesquisa_diaria.bat` (usa `scripts\windows\agendar.ps1`) |
| Versões exatas testadas com Python 3.12 | `requirements-lock-py312.txt` |
| Relatório da auditoria (com a situação após as correções) | `docs/AUDIT_REPORT.md`, `docs/AUDIT_REPORT_v10.md` |
| Testes da v10, APIs, migração e mudanças | `docs/TEST_REPORT_v10.md`, `docs/LIVE_DESK_API.md`, `docs/MIGRATION_v10.md`, `CHANGELOG_v10.md` |
| Resultados reais já executados | `data/lab.db`, `data/results`, `data/registry`, `data/reports`, `research/RESEARCH_RUN_001/`, `docs/CYCLE_1_REPORT.md`, `docs/VALIDATION_REPORT.md` |
| Dados de mercado já baixados e validados (Parquet) | `data/parquet` |

Não vêm no pacote: `.venv` (é criado pela instalação), `data/raw` (cópia bruta opcional das respostas das APIs;
nenhum código a lê) e caches.

## 2. Instalação

Pré-requisitos: Windows 11 64 bits e Python 3.12 64 bits do python.org (com o lançador `py`, marcado por padrão
no instalador). Outras versões do Python podem continuar instaladas.

1. Extraia o ZIP numa pasta **sem acentos e fora do OneDrive**, por exemplo `C:\lab\ai-trading-research-lab`
   (o OneDrive pode travar o banco SQLite durante a sincronização).
2. Dê dois cliques em `setup_windows.bat` (ou rode-o num Prompt de Comando dentro da pasta).

O script:

1. procura o Python 3.12 nesta ordem: `py -3.12-64`, `py -3.12`, `%LocalAppData%\Programs\Python\Python312\python.exe`,
   `%ProgramFiles%\Python312\python.exe`; confere que é 3.12 e 64 bits e para com erro se não for;
2. cria `.venv` com esse Python (se já existir um `.venv` de outra versão, apaga e recria);
3. instala as dependências com `pip install -c requirements-lock-py312.txt -e ".[dev,mcp]"`;
4. ajusta `.mcp.json` e os hooks do Claude Code para `.venv\Scripts\python.exe` (`scripts\configure_windows.py`);
5. `lab init` (cria o que falta e migra o banco para o esquema v10; não apaga nada) e `lab doctor`;
6. roda a suíte de testes e grava o resultado em `data\logs\pytest_windows.txt` (pule com `setup_windows.bat sem-testes`).

`lab doctor` retorna "ambiente pronto." ou diz quais verificações falharam. Testes com rede ficam desligados por
padrão; para rodá-los: `.venv\Scripts\python.exe -m pytest -m network`.

## 3. Operação

| Tarefa | Comando |
|---|---|
| Abrir o dashboard (http://localhost:8501) | `iniciar_dashboard.bat` |
| Live Trading Desk (serviços em segundo plano + dashboard em /desk) | `iniciar_live_desk.bat`; parar: `parar_live_desk.bat` (ou `parar_live_desk.bat emergencia`) |
| Iniciar a pesquisa autônoma de 7 dias | `iniciar_pesquisa.bat` (continua o calendário gravado) ou `iniciar_pesquisa.bat novo` (Dia 1 = hoje às 21:00) |
| Ver o estado | `.venv\Scripts\lab.exe program status` |
| Parar com segurança | `parar_pesquisa.bat` (o passo em curso termina, nada novo começa) |
| Parar imediatamente | `parar_pesquisa.bat forcar` |
| Parar e desativar o agendamento | `parar_pesquisa.bat tudo` |
| Retomar | `iniciar_pesquisa.bat` (remove o STOP; o dia interrompido continua do passo em que parou) |
| Agendar sem janela aberta | `agendar_pesquisa_diaria.bat` (tarefa diária às 21:00, repetida a cada 15 min por 8 h) |
| Ver/remover o agendamento | `agendar_pesquisa_diaria.bat status` / `agendar_pesquisa_diaria.bat remover` |
| Rotina diária COM IA (tem custo, veja a seção 5) | `agendar_pesquisa_diaria.bat ia 02:30 economico` / `agendar_pesquisa_diaria.bat ia-remover` |

Use **um** dos dois mecanismos para o programa: a janela minimizada do `iniciar_pesquisa.bat` **ou** a tarefa do
`agendar_pesquisa_diaria.bat`. Se os dois estiverem ativos não há execução dupla (há uma trava com PID e horário
de criação do processo), mas não há vantagem.

Como o programa decide: a cada verificação, `lab program run-due` roda no máximo um dia novo por noite, só dentro
da janela de 8 h que começa às 21:00 (America/Sao_Paulo, independente do fuso do PC), retoma dias falhos ou
interrompidos (até 3 tentativas) e, se uma noite foi perdida (PC desligado), executa o dia pendente na noite
seguinte. Detalhes: `docs/RESEARCH_PROGRAM.md`.

O PC precisa estar ligado e com o usuário conectado nas noites do programa (as tarefas são do usuário atual, sem
senha e sem administrador). A tarefa tem "despertar para executar", mas isso depende da configuração de energia.

Arquivos para acompanhar: `research\PROGRAM_7D\logs\program.log`, `research\PROGRAM_7D\logs\scheduler.log`,
`research\PROGRAM_7D\dayN\DAY_N.md`, `research\PROGRAM_7D\FINAL_REPORT.md` (Dia 7), `research\memory\MEMORY.md`.

**Sobre o calendário que vem no pacote:** o estado em `research\PROGRAM_7D\state.json` foi criado com início em
2026-12-05. Se você iniciar depois, `iniciar_pesquisa.bat` executa os dias pendentes, um por noite. Para começar
um calendário novo a partir de hoje, use `iniciar_pesquisa.bat novo` (o banco e as hipóteses anteriores não são
apagados). O mesmo programa também foi deixado rodando no contêiner de nuvem onde o pacote foi gerado; aquele
contêiner é efêmero e o banco dele é outro: os resultados de lá não aparecem no seu PC e vice-versa.

## 4. Situação de cada funcionalidade

Legenda: **Testado** = suíte automática executada com sucesso; **Executado de verdade** = usado com dados reais
e resultado gravado no banco; **Não testado no Windows** = escrito para Windows, mas nunca executado num Windows.

| Funcionalidade | Implementada | Evidência | Depende de configuração adicional |
|---|---|---|---|
| Dados públicos Binance/Hyperliquid, validação, Parquet | sim | testes; executado de verdade (91 datasets no banco) | rede; o funding da Binance deu HTTP 451 no servidor de nuvem (pode funcionar no seu PC) |
| Motor de backtest | sim | testes com conta à mão; executado de verdade (75 backtests) | — |
| Validação em quatro gates | sim | testes; executado de verdade (30 hipóteses REPROVADO; 4 do Dia 2 do programa ainda em teste/registradas; nenhuma aprovada) | — |
| Dashboard Streamlit | sim | testes das consultas e ações; não aberto num navegador Windows | — |
| Research Run 001 | sim | executado de verdade (10 hipóteses, todas REPROVADO) | — |
| Programa de 7 dias (`lab program`) | sim | 14 testes; no banco do contêiner de nuvem o Dia 1 terminou (6 hipóteses, todas REPROVADO) e o Dia 2 foi interrompido no meio (retoma sozinho) | agendamento (seção 3) |
| Scripts `.bat` e `agendar.ps1` | sim | **não testados no Windows** (gerados e revisados num Linux) | Windows 11, PowerShell |
| Correções de processo para Windows (psutil, árvore de processos, trava com horário de criação, sem `resource`) | sim | testes que simulam o Windows (`tests/test_windows_compat.py`); não executados num Windows | — |
| Rotina diária com IA (`lab daily`) e sistema multiagente | sim | testes com um Claude Code falso; 1 ciclo real executado no Linux (US$ 0,9319 estimados) | Claude Code instalado e autenticado; **não testado no Windows** |
| Paper trading em tempo real | sim | testes; nenhuma sessão real aberta (nenhuma hipótese elegível) | uma hipótese aprovada e confirmação humana |
| Live Trading Desk: coletor WebSocket/REST da Hyperliquid | sim | testes com servidor WebSocket local (reconexão, ping/pong, atraso); teste com a API real; executado de verdade no Linux por horas (10 ativos) | rede; **não testado no Windows** |
| Live Trading Desk: motor simulado, risco, kill switch, emergência | sim | testes com conta à mão; executado de verdade com 3 instâncias do sandbox e dados reais | nenhuma hipótese elegível para a carteira principal |
| Live Trading Desk: interface (10 páginas) e radar neural | sim | aberta num navegador (Chromium, Linux) com dados reais e capturas de tela; não aberta num Windows | — |
| Live Trading Desk: IA (HYBRID / AI RESEARCH) e limites de custo | sim | testes com Claude falso (FREE nunca chama; limites dia/semana/mês; cache); **nenhuma chamada paga feita** | Claude Code autenticado e ativação manual |
| VectorBT e Numba (opcionais) | verificação cruzada opcional | testes pulados sem as bibliotecas | `pip install vectorbt` (fora do lock 3.12) |

Compatibilidade de bibliotecas: todas as 60 versões de `requirements-lock-py312.txt` têm wheel binária para
Windows 64 bits e Python 3.12 (verificado com `pip download --platform win_amd64 --python-version 3.12
--only-binary=:all:`), então nada precisa ser compilado. A suíte completa foi executada com Python 3.12.3 no
Linux com essas mesmas versões; o resultado está no relatório de entrega e em `data\logs\pytest_windows.txt`
depois que você rodar o `setup_windows.bat`.

Limitação estrutural já registrada (ADR-055): com 1000 permutações e a família de Holm acima de 10 hipóteses,
nenhum p ajustado do gate 2 fica abaixo de 0,01. Com 22 hipóteses no banco, **nenhuma estratégia nova pode ser
aprovada** sem uma decisão humana sobre o protocolo (mais permutações ou outra política para a família), com ADR.
O programa não muda critérios.

## 5. Como os agentes acessam o Claude

O programa de 7 dias **não usa IA** (`[program].ai_enabled = false`, orçamento 0): roda sem conta e sem custo.

A IA só entra na **rotina diária** (`lab daily run`, botão na página *Rotina diária* ou tarefa agendada com
`agendar_pesquisa_diaria.bat ia ...`) e nos ciclos manuais. Fluxo:

1. O Python abre um ciclo de pesquisa com limites (`research_cycles`) e chama o **Claude Code** como subprocesso:
   `claude -p <instruções> --agent research-coordinator --mcp-config .mcp.json --strict-mcp-config
   --max-budget-usd <teto do modo> --output-format json --model <modelo do coordenador>`, com lista fechada de
   ferramentas permitidas. Nunca com `--permission-mode bypassPermissions`.
2. O Claude Code inicia o servidor MCP local `trading-lab` (`.venv\Scripts\python.exe -m
   trading_lab.mcp_server.server`, 26 ferramentas). Os agentes (`.claude/agents/`) **só** agem por essas
   ferramentas; os números vêm do motor Python, não do modelo.
3. O hook `.claude/hooks/lab_guard.py` bloqueia edição de código/critérios durante o ciclo e soma tokens e custo
   estimado em `token_usage`; o Python interrompe o ciclo ao atingir o teto de tokens, custo, tempo ou CPU.

O modelo nunca vê chaves de corretora (não existem) e não pode alterar critérios de validação.

### Instalação do Claude Code no Windows

- Use o **instalador nativo** (`claude.exe`), conforme a documentação oficial do Claude Code
  (https://code.claude.com/docs). A instalação via npm cria `claude.cmd`, que o laboratório **recusa** com uma
  mensagem clara: o cmd.exe cortaria as instruções de várias linhas.
- A documentação do Claude Code para Windows pede o Git for Windows; os hooks deste projeto usam
  `$CLAUDE_PROJECT_DIR`, que é expandido pelo shell que o Claude Code usa para hooks. Confira na documentação
  oficial e teste com um ciclo curto antes de agendar.
- Se o `claude.exe` não estiver no PATH, aponte o caminho em `config\local.toml`:
  ```toml
  [daily]
  ai_command = "C:/Users/SEU_USUARIO/.local/bin/claude.exe"
  ```

### Credenciais

Uma das duas (nenhuma é guardada pelo laboratório):

- **Login do Claude Code** (rode `claude` uma vez e faça login): assinatura Claude (Pro/Max) ou conta do Console
  da Anthropic. Com assinatura, o uso consome os limites do plano; com conta do Console, é cobrado por token.
- **Variável `ANTHROPIC_API_KEY`** (chave do Console da Anthropic): uso cobrado por token na conta da API. Se a
  variável estiver definida, o Claude Code pode usá-la no lugar do login; confira com `claude` → `/status` qual
  autenticação está ativa.

Não coloque a chave em arquivos do projeto: `.claude/settings.json` nega a leitura de `.env`, `*.key` e `*.pem`.

### Custos

| Modo da rotina | Teto de custo por execução (`--max-budget-usd` e limite do ciclo) | Tokens | Modelo do coordenador |
|---|---|---|---|
| econômico | US$ 2 | 800 mil | haiku |
| padrão | US$ 6 | 2 milhões | sonnet |
| aprofundado | US$ 15 | 4 milhões | sonnet |

Teto absoluto por ciclo: `[agents].max_cost_usd_per_cycle = 15`. Os subagentes usam o modelo do próprio arquivo
(`sonnet` ou `haiku`). O custo mostrado pelo laboratório é uma **estimativa** feita com a tabela de preços de
`[agents.pricing]` em `config/lab.toml`; confira os preços atuais na página de preços da Anthropic e ajuste a tabela
em `config\local.toml` se necessário. A cobrança real é a da sua conta Anthropic. Exemplo de escala: uma rotina
diária no modo econômico, todos os dias, tem teto de US$ 2 × 30 = US$ 60 por mês; o gasto real tende a ser menor,
mas não há garantia. Até agora o único ciclo real com IA custou US$ 0,9319 estimados (26.922 tokens, tabela
`token_usage`).

Nada com IA é agendado pela instalação. Só `agendar_pesquisa_diaria.bat ia ...` cria uma tarefa com custo.

## 6. Problemas comuns

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| "Python 3.12 nao encontrado" | instalado sem o lançador ou em outro caminho | reinstale o Python 3.12 64 bits do python.org com o lançador `py` |
| `lab doctor` com código 2 | falha de rede (fontes públicas) | verifique internet/proxy; o laboratório segue com os dados gravados |
| Funding da Binance com HTTP 451 | bloqueio regional da API | os perpétuos são recortados ao fim do funding; nenhuma lacuna é preenchida |
| "é um script .cmd" na rotina com IA | Claude Code instalado via npm | instalador nativo ou `ai_command` apontando para o `claude.exe` |
| "database is locked" | OneDrive/antivírus na pasta | mova a pasta para fora do OneDrive |
| Tarefa agendada não roda | PC desligado/usuário desconectado | `agendar_pesquisa_diaria.bat status`; a noite perdida é recuperada na noite seguinte |
