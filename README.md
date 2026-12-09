# cls.nowcast

**Nowcast**: gera as sequências de treino de um modelo de nowcasting de chuva (RainNet) a partir dos volumes `.mvol` (GAMIC) dos radares meteorológicos.

Cada sequência é uma janela de 5 slots consecutivos de 10 min de um radar: 4 CAPPIs de entrada + 1 CAPPI alvo. Os CAPPIs são arrays `.npy` (float32, dBZ, 1 km/px, nível de 3000 m acima do radar), um preset por alcance:

| Alcance | Preset | Grade |
|---|---|---|
| 250 km | `nwc250v2` | ±250 km, 500 × 500 |
| 400 km | `nwc400v2` | ±300 km, 600 × 600 (a 3000 m não há cobertura além de ~320 km) |

Nos arrays, **−9999** é fora da cobertura do feixe, **−32** é coberto sem eco, e o resto é a refletividade medida.

**O banco é o `catalog.db` compartilhado com o 21.mvol.** O mvol baixa os `.mvol`, registra cada um na tabela `volumes` e aplica a retenção; o nowcast só lê `volumes` e escreve nas suas tabelas: `cappi_products` (todo CAPPI, observado ou interpolado), `sequences` e `processing_log`. O nowcast nunca apaga nem move um `.mvol`, e a retenção do mvol guarda o `.mvol` de todo volume ainda sem CAPPI (a view `cappi_pending`, definida aqui). O esquema do banco é do repo `cls.common` (`cls_common.dbase.schema`), aplicado no deploy; os programas só conferem a versão.

Dois crons, cada um com sua trava, rodam depois do `vol_register.sh` do mvol e toleram rodar ao mesmo tempo:

1. **conversão** (`nwc_convert.sh` → `nwcConvert.py`): `.mvol` → CAPPI `.npy` para cada volume pendente, em três fases: reserva serial no banco, cálculo num pool de processos (Py-ART), gravação serial. Uma falha é tentada de novo nos ciclos seguintes, até `max_retries`;

2. **interpolação e sequências** (`nwc_interpol.sh`):
   - `nwcInterpolate.py` preenche as lacunas curtas (até `max_gap` slots, com um volume **observado** de cada lado) por optical flow Farnebäck, com a mistura em Z linear. Uma lacuna com volume ainda não convertido fica para o próximo ciclo;
   - `nwcSequences.py` reconstrói a tabela `sequences` inteira: aceita a janela cujo alvo é observado, cujos arquivos existem e cuja cobertura (`valid_fraction`) e chuva (`rain_fraction`) passam nos limites do `config.ini`. `quality` é 0 (só observados) ou 1 (com interpolado).

As duas etapas usam o mesmo modelo de série temporal por radar (`apps/tline/`, `Timeline`): cada volume é associado ao slot contado a partir do **anterior**, não de uma grade fixa, porque os radares derivam (580–620 s por volume).

Fora dos crons, o `nwc_check.sh` alarma (códigos Nagios) e o `nwcCapGen.py` desenha um CAPPI em PNG.

## Arquivos

- `nwc_convert.sh` - ponto de entrada (cron) da conversão: trava de instância (`flock -n`), venv, `nwcConvert.py` e o heartbeat
- `nwc_interpol.sh` - ponto de entrada (cron) da interpolação e das sequências: trava, venv, `nwcInterpolate.py` → `nwcSequences.py` e o heartbeat
- `nwc_check.sh` - verificação externa: a idade dos dois heartbeats, numa linha no estilo Nagios
- `nwc_common.sh` - só funções: `log`, `check_log_size`, `nwc_enter_run_dir`, `nwc_setup_python`
- `nwc_cfg.sh` - só ambiente (todas `NWC_*`): caminhos, travas, heartbeats, venv e a trava `CLS_ENV=test`
- `config.ini` - os parâmetros do algoritmo (timeline, interpolação, sequências, conversão) e os caminhos padrão
- `apps/` - os programas:
  - `nwcConvert.py`: `.mvol` → CAPPI `.npy` + `cappi_products`
  - `nwcInterpolate.py`: lacunas curtas → CAPPIs interpolados
  - `nwcSequences.py`: séries → tabela `sequences`
  - `nwcCapGen.py`: `.npy` → PNG (anéis a cada 50 km)
- `apps/work/` - módulos de apoio, importados como `import work.nwc_xxx`:
  - `nwc_database.py`: acesso ao `catalog.db`, transações, conferência do esquema e a view `cappi_pending`
  - `nwc_config.py`: leitura e validação do `config.ini`
  - `nwc_presets.py`: os ids de produto ativos e legados por alcance
  - `nwc_cappi_cfg.py`: os parâmetros de grade de cada preset
  - `nwc_cappi_path.py`: a regra de localização dos CAPPIs (sempre pelo nome do arquivo)
  - `nwc_series.py`: linhas do banco → `Timeline`
  - `nwc_pool.py`, `nwc_atomic_io.py`, `nwc_cli.py`, `nwc_time.py`: pool de processos, escrita atômica, banner de log e filtros do dry-run, conversão de horários
- `apps/tline/` - o modelo de série temporal (`Timeline`, `TimeSlot`, `CappiRecord`, `TimelineCollection`)
- `apps/cappi/` - o núcleo de CAPPI (`cp_core`: leitura do radar, grade, extração do nível e da cobertura)
- `test/` - testes (pytest)

`cls_common.sh` (log, rotação, heartbeat, guarda de ambiente de teste) e o pacote Python `cls_common` (registro de volume, leitores `.mvol`, esquema do banco) vêm do repo `cls.common`, pelo `CLS_LIB`/`CLS_PYLIB` do `cls.env` da instalação.

O guia de manutenção (`.doc/guia_manutencao.md`), as decisões (`.doc/DECISOES.md`) e o `CLAUDE.md` descrevem o contrato com o mvol, o algoritmo, o mapa do código e as armadilhas.

## Dependências

`bash`, coreutils e `flock`.

Python 3 com numpy, Py-ART, h5py e OpenCV (`cv2`); o `nwcCapGen.py` usa também matplotlib. Não há `requirements.txt`: os scripts ativam o venv `NWC_VENV` (padrão `~/.venv`, o mesmo do 25.oflow e do monrad) se existir, senão usam o `python3` do sistema.

O 21.mvol rodando na mesma máquina: é ele que registra os volumes no `catalog.db` (SQLite não pode ser compartilhado pela rede).

Para os testes: pytest, o venv com Py-ART/h5py, e o checkout de `cls.common` (variáveis `CLS_LIB`/`CLS_PYLIB` ou o diretório irmão).

## Instalação

1. Clone o repo e o `cls.common`. Copie `cls.common/etc/cls.env.example` para `~/.config/cls/cls.env` (ou aponte `CLS_ENV_FILE`) e defina `CLS_LIB` e `CLS_PYLIB`. Sem `CLS_LIB`, os scripts param com erro.

2. Migre o esquema do banco (faça um backup antes):

   ```bash
   python3 -m cls_common.dbase.schema <catalog.db>        # --check, --dry-run
   ```

   Os programas não criam tabelas: num banco com esquema de outra versão, saem com erro.

3. Ajuste os caminhos se preciso. Banco e CAPPIs: `NWC_DBASE_FILE`/`NWC_CAPPI_DIR` do ambiente > `CLS_DBASE_FILE`/`CLS_CAPPI_DIR` do `cls.env` (os mesmos do mvol e do oflow) > `[paths]` do `config.ini`. A raiz de execução (`config.ini`, `logs/`, `data/state/`) é `NWC_PATH` (padrão: o diretório do repo). Os parâmetros do algoritmo ficam no `config.ini`; numa máquina com muitos núcleos, defina `workers` em `[convert]` e `[interpolate]` (com `0`, cada etapa abre CPUs − 1 processos).

4. Crontab, **depois** das linhas do `vol_sync.sh` e do `vol_register.sh` do mvol:

   ```
   */10 * * * * bash <repo>/nwc_convert.sh > /dev/null 2>&1
   */10 * * * * bash <repo>/nwc_interpol.sh > /dev/null 2>&1
   */10 * * * * bash <repo>/nwc_check.sh > /dev/null || <notificar>
   ```

   O `<notificar>` é o canal da casa (e-mail, Nagios, …); o projeto não tem um. Se a execução anterior ainda estiver rodando, a nova sai com 0 sem fazer nada.

## Saídas

- `<cappi_dir>/<preset>/<R>_<A>/<R>_<A>_<timestamp>.npy`: os CAPPIs, observados e interpolados no mesmo lugar (`timestamp` = epoch UTC do horário no nome do `.mvol`);
- `catalog.db`:
  - `cappi_products`: um registro por CAPPI, chave `(radar, alcance, timestamp, preset)`, com `origin` (`observed`/`interpolated`), `status` (PROCESSING/DONE/FAILED), tentativas e estatísticas (`valid_fraction`, `rain_fraction`, …);
  - `sequences`: as janelas aceitas (`input_1..input_4`, `target`, `quality`, `preset`). A tabela é reescrita a cada ciclo, então o `id` muda; a chave natural é `(radar, alcance, target, preset)`;
  - `processing_log`: as falhas e os sucessos da conversão (`process_volume`) e da interpolação (`interpolate`);
- `$NWC_PATH/data/state/nwc_convert.ok`, `nwc_interpol.ok`: heartbeats do último ciclo em que todas as etapas saíram com 0, lidos pelo `nwc_check.sh`.

Os logs ficam em `$NWC_PATH/logs/` (`nwc_convert.log`, `nwc_interpol.log`, o fluxo de cada cron; `<etapa>.err`, o stderr de cada programa; `nwcInterpolate.log`/`nwcSequences.log`, o stdout das duas etapas; `nowcast.log`, o log do Python), com rotação em 10 MB.

Códigos de saída do `nwcConvert.py`: 0 ok, 3 algum volume falhou (aviso; tentado de novo no próximo ciclo), 2 fatal (esquema/banco), 1 exceção não tratada (venv sem Py-ART, sem `config.ini`, …).

## Alarme

```bash
bash nwc_check.sh
```

Sai com 0 OK, 2 CRITICAL (heartbeat com mais de `NWC_CHECK_MAX_AGE_MIN`, padrão 60 min) ou 3 UNKNOWN (heartbeat ausente ou ilegível). Um ciclo com algum volume que falhou na conversão não grava o heartbeat, então uma falha que se repete a cada ciclo também alarma.

## Uso manual

Os dry-runs não escrevem nada e mostram o que o próximo ciclo faria:

```bash
python3 apps/nwcConvert.py --dry-run                                               # fila de conversão
python3 apps/nwcInterpolate.py --dry-run -s CGU-250 --timeline --from 2026-06-15   # lacunas e arquivos a gerar
python3 apps/nwcSequences.py --dry-run -s CGU-250 --from 2026-06-15                # sequências projetadas
python3 apps/nwcCapGen.py <arquivo.npy> --out-dir /tmp/png                         # CAPPI → PNG
```

Os filtros (`-s`, `--from`, `--to`) valem só para a listagem; sem `--dry-run` são recusados, porque a execução real sempre processa todas as séries. Os programas leem o `config.ini` do diretório corrente (rode da raiz do repo ou de `NWC_PATH`).

**Rodar as etapas sem `--dry-run` escreve no banco e nos CAPPIs configurados.** Num banco cujos `.npy` não estão em `cappi_dir`, o `nwcSequences.py` acharia todos os arquivos ausentes e esvaziaria `sequences`.

## Testes

```bash
~/.venv/bin/python3 -m pytest
bash -n nwc_convert.sh nwc_interpol.sh nwc_check.sh nwc_common.sh nwc_cfg.sh
shellcheck -x -S warning nwc_convert.sh nwc_interpol.sh nwc_check.sh
```

Os testes dos scripts rodam cópias em `tmp_path` com etapas falsas, e nunca tocam no `data/` do repo.

Para rodar de ponta a ponta sem tocar na produção, use o ambiente de teste com dados reais do `cls.test` (`test_env.md` de lá): o `tst_setup.sh` monta o ambiente e o `tst_cycle.sh` roda os scripts de produção nele. Com `CLS_ENV=test`, todo caminho fora de `CLS_TST_ROOT` é recusado antes de qualquer escrita.
