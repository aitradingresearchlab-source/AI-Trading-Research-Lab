# Migração 0.9.0 → 10.0.0 (preservando banco e resultados)

A v10.0 **não altera** o `data/lab.db` (esquema, hipóteses, backtests, auditoria), os Parquet nem a pasta `research/`.
O Live Trading Desk usa um banco **novo e separado**, `data/desk.db`, criado vazio na primeira execução.

## Windows (pacote ZIP)

1. Pare o que estiver rodando: `parar_pesquisa.bat` (e feche o dashboard).
2. **Backup**: copie a pasta inteira da instalação antiga (no mínimo `data\` e `research\`).
3. Extraia o ZIP da v10.0 numa pasta nova, por exemplo `C:\lab\ai-trading-research-lab-v10`.
4. Copie da instalação antiga para a nova, substituindo:
   * `data\lab.db` (e `lab.db-wal`/`lab.db-shm`, se existirem, com tudo parado);
   * `data\parquet\`, `data\results\`, `data\registry\`, `data\reports\`, `data\raw\` (se usar);
   * `research\` (programa de 7 dias, memória, rodadas);
   * `config\local.toml`, se você tiver um.
5. Rode `setup_windows.bat` na pasta nova. Ele recria o `.venv` com Python 3.12, instala as dependências do lock
   (inclui `websockets`), roda `lab init` (idempotente: não apaga nem reescreve dados) e a suíte de testes.
6. Confira: `.venv\Scripts\lab.exe status` (mesmas contagens de antes) e `.venv\Scripts\lab.exe program status`.
7. Reative o agendamento se usava: `agendar_pesquisa_diaria.bat` (as tarefas apontam para a pasta do projeto).
8. Para o desk: `iniciar_live_desk.bat`.

## Instalação existente via git / pip

```bash
git pull
pip install -c requirements-lock-py312.txt -e ".[dev,mcp]"
lab init
python -m pytest
```

## O que muda

| Item | Antes | v10.0 |
|---|---|---|
| `data/lab.db` | esquema atual | **sem mudança** |
| `data/desk.db` | não existia | criado vazio por `lab desk start`/dashboard |
| `config/lab.toml` | — | novas seções `[desk]`, `[desk.scanner]`, `[desk.engine]`, `[desk.ai]` (o `local.toml` continua valendo) |
| Dashboard | 10 páginas | 2 seções: "Research Lab" (as mesmas 10; "Market Intelligence" renomeada para "Market Data (pesquisa)") e "Live Trading Desk" (10 novas) |
| Dependências | — | `websockets` declarado (a mesma versão 17.4 já estava no lock) |
| Critérios de validação | — | **sem mudança** (mesmo hash do protocolo) |

## Desfazer

Pare os serviços (`parar_live_desk.bat`), volte à pasta antiga. O `desk.db` pode ser apagado sem afetar o Research Lab.
