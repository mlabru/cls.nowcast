# -*- coding: utf-8 -*-
"""
Centro Logístico de Simulação Meteorológica
Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo

nwcRecover
recoloca na fila os produtos DONE cujo .npy não existe mais em disco (ex.: o
CAPPI gravado num disco que depois saiu do ar), usando os mecanismos de
nova tentativa do próprio pipeline:

  - observado: vira FAILED com attempts = 0; o nwcConvert o reconverte do
    .mvol no próximo ciclo (db.volumes_to_convert: FAILED com tentativas
    sobrando);
  - sintético (interpolado/previsto): é apagado (db.delete_product); o
    nwcInterpolate refaz a lacuna quando as âncoras estiverem prontas.

Enquanto um observado espera a reconversão, a lacuna vizinha fica "ocupada"
para o nwcInterpolate (db.occupied_rows), que deixa de falhar a cada ciclo
lendo uma âncora sem arquivo.

A busca (fase de leitura) e a gravação são separadas: o stat dos .npy roda
fora de transação, e a gravação, numa única transação de escrita, confere
de novo cada linha (arquivo ainda ausente, linha ainda DONE, mesma origem).
Cada alteração vai para processing_log com o motivo.

    python3 apps/nwcRecover.py                        # só lista (simulação)
    python3 apps/nwcRecover.py --desde 2026-12-08     # só updated_at >= data
    python3 apps/nwcRecover.py --aplicar --motivo "..."

o banco é o do cron (o crontab exporta NWC_DBASE_FILE com o catálogo do
cls.mvol); sem ele, vale CLS_DBASE_FILE/config.ini, que apontam para
./data/dbase/catalog.db.  Rode como o cron:

    NWC_DBASE_FILE=~/Public/cls.mvol/data/dbase/catalog.db python3 apps/nwcRecover.py

códigos de retorno: 0 ok (nada a fazer ou tudo aplicado/listado), 2 erro
fatal (esquema, banco).

2026.dez  mlabru  initial version: recuperação dos 30 CAPPIs perdidos com
                  /mnt/usr.L02 em 2026-12-11 (ver processing_log)
"""
# < imports >──────────────────────────────────────────────────────────────────────────

# python library
from __future__ import annotations

import argparse
import dataclasses
import logging
import pathlib
import sys

# local
import work.nwc_cli as cli
import work.nwc_config as cf
import work.nwc_database as db

# < logging >──────────────────────────────────────────────────────────────────────────

M_LOG = logging.getLogger(__name__)

# < constants >────────────────────────────────────────────────────────────────────────

CI_RC_OK    = 0
CI_RC_FATAL = 2

CS_MOTIVO_PADRAO = "CAPPI ausente em disco"

# < classes >──────────────────────────────────────────────────────────────────────────

@dataclasses.dataclass(frozen=True)
class SMissing:
    """produto DONE sem .npy em disco"""
    id: int
    radar: str
    alcance: int
    timestamp: int
    origin: str
    preset: str
    cappi_path: str

# ═════════════════════════════════════════════════════════════════════════════════════
# busca
# ═════════════════════════════════════════════════════════════════════════════════════

# ─────────────────────────────────────────────────────────────────────────────────────
def find_missing(fs_desde: str | None) -> list[SMissing]:
    """
    produtos DONE cujo cappi_path não existe.  A transação de leitura só
    copia as linhas; o stat dos arquivos roda depois, sem segurar o banco.

    :param fs_desde: só linhas com updated_at >= fs_desde (None = todas)
    """
    ls_sql = """SELECT id, radar, alcance, timestamp, origin, preset, cappi_path
                FROM   cappi_products
                WHERE  status = ?
                AND    cappi_path IS NOT NULL"""
    ltpl_params: tuple = (db.CI_STATUS_DONE,)

    if fs_desde:
        ls_sql += " AND updated_at >= ?"
        ltpl_params += (fs_desde,)

    with db.transaction() as ldb:
        ldb.cursor.execute(ls_sql + " ORDER BY radar, alcance, timestamp", ltpl_params)
        llst_rows = ldb.cursor.fetchall()

    return [SMissing(*l_row) for l_row in llst_rows
            if not pathlib.Path(l_row["cappi_path"]).exists()]

# ═════════════════════════════════════════════════════════════════════════════════════
# gravação
# ═════════════════════════════════════════════════════════════════════════════════════

class _Simulacao(Exception):
    """força o rollback do db._transaction (que desfaz em qualquer Exception)"""

# ─────────────────────────────────────────────────────────────────────────────────────
def _still_missing(f_ldb: db.SDatabase, f_item: SMissing) -> bool:
    """a linha continua DONE, com a mesma origem, e o arquivo continua ausente?"""
    if pathlib.Path(f_item.cappi_path).exists():
        return False

    f_ldb.cursor.execute("SELECT origin, status FROM cappi_products WHERE id = ?",
                         (f_item.id,))
    l_row = f_ldb.cursor.fetchone()

    # sqlite3.Row (row_factory do SDatabase): compara campo a campo, não como tupla
    return (l_row is not None and l_row["origin"] == f_item.origin
            and l_row["status"] == db.CI_STATUS_DONE)

# ─────────────────────────────────────────────────────────────────────────────────────
def _requeue_observed(f_ldb: db.SDatabase, f_item: SMissing, fs_motivo: str) -> None:
    """observado -> FAILED attempts=0 (o nwcConvert reconverte do .mvol)"""
    f_ldb.cursor.execute("""UPDATE cappi_products
                            SET    status = ?, attempts = 0, updated_at = ?
                            WHERE  id = ? AND origin = ? AND status = ?""",
                         (db.CI_STATUS_FAILED, db.utc_now_iso(), f_item.id,
                          db.CS_ORIGIN_OBSERVED, db.CI_STATUS_DONE))
    assert 1 == f_ldb.cursor.rowcount

    f_ldb.insert_log(f_item.radar, f_item.alcance, f_item.timestamp,
                     db.CS_STEP_PROCESS, db.CS_LOG_FAILED,
                     f"{f_item.preset}: {fs_motivo}; recolocado na fila de conversão")

# ─────────────────────────────────────────────────────────────────────────────────────
def _drop_synthetic(f_ldb: db.SDatabase, f_item: SMissing, fs_motivo: str) -> None:
    """sintético -> apagado (o nwcInterpolate refaz a lacuna)"""
    assert 1 == f_ldb.delete_product(f_item.radar, f_item.alcance, f_item.timestamp,
                                     f_item.preset)

    f_ldb.insert_log(f_item.radar, f_item.alcance, f_item.timestamp,
                     db.CS_STEP_INTERPOLATE, db.CS_LOG_FAILED,
                     f"{f_item.preset}: {fs_motivo}; produto {f_item.origin} apagado para ser refeito")

# ─────────────────────────────────────────────────────────────────────────────────────
def recover(flst_items: list[SMissing], fs_motivo: str, fb_apply: bool) -> tuple[int, int, int]:
    """
    recoloca os itens na fila numa única transação de escrita; sem fb_apply,
    faz tudo e desfaz (rollback), para validar contra o banco real.

    :returns: (observados recolocados, sintéticos apagados, pulados)
    """
    li_obs = li_syn = li_skip = 0

    try:
        with db.transaction_write() as ldb:
            for l_item in flst_items:
                if not _still_missing(ldb, l_item):
                    M_LOG.info("pulado (mudou desde a busca): %s", l_item)
                    li_skip += 1

                elif l_item.origin == db.CS_ORIGIN_OBSERVED:
                    _requeue_observed(ldb, l_item, fs_motivo)
                    li_obs += 1

                else:
                    _drop_synthetic(ldb, l_item, fs_motivo)
                    li_syn += 1

            if not fb_apply:
                raise _Simulacao()

    except _Simulacao:
        M_LOG.info("simulação: nada gravado (rollback)")

    return li_obs, li_syn, li_skip

# ═════════════════════════════════════════════════════════════════════════════════════
# linha de comando
# ═════════════════════════════════════════════════════════════════════════════════════

# ─────────────────────────────────────────────────────────────────────────────────────
def main(flst_argv: list | None = None) -> int:
    """
    ponto de entrada do programa.

    :param flst_argv: argumentos (None = sys.argv)
    :returns: CI_RC_OK (0) = sucesso, CI_RC_FATAL (2) = erro fatal
    """
    l_parser = argparse.ArgumentParser(
        description="recoloca na fila os produtos DONE sem .npy em disco")
    l_parser.add_argument("--desde", metavar="DATA",
                          help="só produtos com updated_at >= DATA (ISO, ex.: 2026-12-08)")
    l_parser.add_argument("--motivo", default=CS_MOTIVO_PADRAO,
                          help="texto gravado no processing_log")
    l_parser.add_argument("--aplicar", action="store_true",
                          help="grava no banco (sem ele: simula e desfaz)")

    l_args = l_parser.parse_args(flst_argv)

    if not db.ensure_schema():
        return CI_RC_FATAL

    ls_title = "Recover" if l_args.aplicar else "Recover (simulação)"

    with cli.logged_run(ls_title):
        try:
            llst_missing = find_missing(l_args.desde)

            for l_item in llst_missing:
                print(f"{l_item.radar}_{l_item.alcance} {l_item.timestamp} {l_item.origin:12s} "
                      f"{l_item.preset}  {l_item.cappi_path}")

            M_LOG.info("produtos DONE sem arquivo: %d", len(llst_missing))

            if llst_missing:
                li_obs, li_syn, li_skip = recover(llst_missing, l_args.motivo, l_args.aplicar)
                M_LOG.info("observados recolocados: %d, sintéticos apagados: %d, pulados: %d",
                           li_obs, li_syn, li_skip)

        except Exception:
            M_LOG.exception("erro fatal durante a recuperação.")
            return CI_RC_FATAL

    return CI_RC_OK

# ─────────────────────────────────────────────────────────────────────────────────────
# this is the bootstrap process

if "__main__" == __name__:

    # inicialização explícita via cf.init() antes de qualquer uso do módulo.
    cf.G_CONFIG = cf.init()

    sys.exit(main())

# < the end >──────────────────────────────────────────────────────────────────────────
