# Centro Logístico de Simulação Meteorológica
# Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo
#
# nwc_cfg.sh
# configuração de ambiente (onde: código, dados, logs, locks) compartilhada
# por nwc_convert.sh e nwc_interpol.sh
#
# os parâmetros de algoritmo (como: timeline, interpolação, sequências,
# conversão) continuam no config.ini, lido e validado pelo Python
# (apps/work/nwc_config.py).  Precedência de um caminho do pipeline:
# argumento de linha de comando > NWC_* do ambiente > CLS_DBASE_FILE/
# CLS_CAPPI_DIR (cls.env, os mesmos do 21.mvol e do 25.oflow) > [paths] do
# config.ini.  O shell nunca lê o config.ini, e o Python nunca lê este
# arquivo (o nwc_config aplica a mesma precedência a um programa rodado
# direto, sem este arquivo).
#
# sempre "source"ado, nunca executado -- não define "set -e": herda as
# opções de shell de quem importa.
#
# 2026.nov  mlabru  - NWC_DBASE_FILE/NWC_CAPPI_DIR caem para CLS_DBASE_FILE/
#                     CLS_CAPPI_DIR do cls.env, como VOL_DBASE_FILE e
#                     OFL_CATALOG_DB: o cls.env passa a ser a fonte única do
#                     banco e dos CAPPIs para os três projetos
#                   - heartbeats NWC_CONVERT_OK_FILE/NWC_INTERPOL_OK_FILE e o
#                     limite NWC_CHECK_MAX_AGE_MIN (nwc_check.sh), como no
#                     21.mvol (vol_check.sh) e no 25.oflow (ofl_check.sh)
#
# 2026.nov  mlabru  cls_setup_pythonpath: pacote Python comum (cls_common)
#                   por CLS_PYLIB, no lugar dos symlinks apps/{dbase,radar,util}
#
# 2026.nov  mlabru  CLS_LIB obrigatória (passo 2): sai o symlink cls_common.sh
#                   da raiz do repo; sem cls.env/CLS_LIB, erro explícito
#
# 2026.nov  mlabru  - cls.env (CLS_ENV_FILE, padrão ~/.config/cls/cls.env)
#                     carregado antes dos padrões; cls_common.sh vem de
#                     CLS_LIB, com o symlink ao lado do script como reserva
#                   - prefixo met -> cls (cls_log, cls_check_test_env,
#                     CLS_ENV, CLS_TST_ROOT)
#
# 2026.out  mlabru  - NWC_VENV (padrão ~/.venv), sobreponível pelo ambiente,
#                     como o OFL_VENV do 25.oflow
#
#                   - NWC_PATH (antes NWC_HOME, mantido como alias);
#                     NWC_DBASE_FILE/NWC_CAPPI_DIR/NWC_LOG_DIR sobrepõem o
#                     [paths] do config.ini; a trava CLS_ENV=test não lê
#                     mais o config.ini com sed (os caminhos dele são
#                     checados pelo próprio Python, em nwc_config.init)
#
#                   - trava via cls_check_test_env (cls_common.sh, symlink),
#                     comum aos outros projetos
#
# 2026.set  mlabru  initial version (Bash/Linux)

# depends on: bash, cls_common.sh
# shellcheck shell=bash

# < configuração >---------------------------------------------------------------------

# código (apps/*.py) -- o diretório deste arquivo
NWC_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ambiente da instalação (cls.env: CLS_LIB e sobreposições), carregado
# antes dos padrões abaixo; "set -a" exporta para os programas Python.
# Precedência: ambiente do processo > cls.env > padrões deste arquivo (ver
# cls.common/etc/cls.env.example)
CLS_ENV_FILE="${CLS_ENV_FILE:-${HOME:-}/.config/cls/cls.env}"
if [ -r "${CLS_ENV_FILE}" ]; then set -a; source "${CLS_ENV_FILE}"; set +a; fi

# raiz de execução: config.ini, logs/ e data/state/ (o ambiente de teste
# aponta para 03.dat/tst/nowcast).  NWC_HOME é o nome antigo, aceito por
# compatibilidade
NWC_PATH="${NWC_PATH:-${NWC_HOME:-${NWC_LIB_DIR}}}"
NWC_HOME="${NWC_PATH}"

# logs do shell e dos processos filhos; arquivos de estado (locks)
NWC_LOGS="${NWC_PATH}/logs"
NWC_STATE="${NWC_PATH}/data/state"

# locks de instância (um por script: a conversão e a interpolação não se
# atrasam).  O nome .nowcast_instance.lock exclui também um nwc_run.sh
# antigo
NWC_CONVERT_INSTANCE_LOCK="${NWC_STATE}/.nwc_convert_instance.lock"
NWC_INSTANCE_LOCK="${NWC_STATE}/.nowcast_instance.lock"

# heartbeats: último sucesso de cada cron (cls_heartbeat), conferidos pelo
# nwc_check.sh.  Só uma execução em que todos os estágios saíram com 0 grava
# o seu.  [env] limite: 60 min = 6 ciclos de 10 min -- um volume que derruba
# a conversão gasta [convert] max_retries (3) ciclos antes de virar FAILED
# definitivo, e não deve alarmar sozinho
NWC_CONVERT_OK_FILE="${NWC_STATE}/nwc_convert.ok"
NWC_INTERPOL_OK_FILE="${NWC_STATE}/nwc_interpol.ok"
NWC_CHECK_MAX_AGE_MIN="${NWC_CHECK_MAX_AGE_MIN:-60}"

# sobreposições do [paths] do config.ini (vazio = usar o config.ini);
# relativos a NWC_PATH, como os do config.ini.  Banco e CAPPIs:
# NWC_* > CLS_* (cls.env) > config.ini
NWC_DBASE_FILE="${NWC_DBASE_FILE:-${CLS_DBASE_FILE:-}}"
NWC_CAPPI_DIR="${NWC_CAPPI_DIR:-${CLS_CAPPI_DIR:-}}"
NWC_LOG_DIR="${NWC_LOG_DIR:-}"

export NWC_DBASE_FILE NWC_CAPPI_DIR NWC_LOG_DIR

# virtualenv dos estágios (Py-ART, h5py, OpenCV); sem ele, o python3 do
# sistema (nwc_setup_python, em nwc_common.sh)
NWC_VENV="${NWC_VENV:-${HOME:-/home/$(id -un)}/.venv}"

# limite de tamanho dos logs (10MB), usado na rotação simples
GI_LOG_MAX_SIZE=$((10 * 1024 * 1024))

# < trava do ambiente de teste >-------------------------------------------------------

# cls_check_test_env (cls_common.sh, compartilhado pelos projetos cls)
# CLS_LIB (cls.env) é obrigatória: sem ela não há cls_common.sh -- falha
# aqui, com a causa, em vez de num "command not found" mais adiante
if [ ! -r "${CLS_LIB:-}/cls_common.sh" ]; then
    echo "[error]: CLS_LIB='${CLS_LIB:-}' sem cls_common.sh; defina-a no cls.env (${CLS_ENV_FILE:-~/.config/cls/cls.env})" >&2
    exit 1
fi
source "${CLS_LIB}/cls_common.sh"

# com CLS_ENV=test (cls.test), NWC_PATH e as sobreposições acima
# (relativas a NWC_PATH) precisam estar dentro de CLS_TST_ROOT.  Roda no
# source, antes de qualquer mkdir/log/lock de quem importou
cls_check_test_env -b "${NWC_PATH}" "${NWC_PATH}" "${NWC_DBASE_FILE}" \
                      "${NWC_CAPPI_DIR}" "${NWC_LOG_DIR}" || exit 1

# < pacote Python comum >--------------------------------------------------------------

# cls_common (dbase, radar, util; CLS_PYLIB no cls.env) no PYTHONPATH,
# exportado para todo programa Python chamado daqui (cls_common.sh)
cls_setup_pythonpath || exit 1

# < the end >--------------------------------------------------------------------------
