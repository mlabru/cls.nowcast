# -*- coding: utf-8 -*-
"""
Centro Logístico de Simulação Meteorológica
Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo

test_database
testes do nwc_database: transações, operações do nowcast e o esquema (só
conferido aqui: a DDL é do cls_common.dbase.schema, migrado no deploy)

2026.dez  mlabru  .mvol ilegível (volumes.status FAILED): não pendente nem ocupa
2026.nov  mlabru  sem DDL própria: saem o contrato de DDL com o vol_dbase (há
                  um texto só, no cls_common.dbase.schema) e os testes de
                  "banco criado pelo 21.mvol"; entram estágio recusando banco
                  não migrado e create_schema sem criar tabelas.  O ALTER do
                  sequences antigo foi para cls.common/test/test_schema.py
2026.nov  mlabru  contrato contra cls_common.dbase.vol_dbase (pacote comum), sem
                  skipif: o caminho 21.mvol/04.dvl sumira e o teste era pulado
2026.set  mlabru  vol_dbase.py do 21.mvol agora em apps/dbase/ (o contrato
                  de DDL era pulado em silêncio com o caminho antigo)
2026.set  mlabru  view cappi_pending (criada no banco do 21.mvol, recriada
                  quando os presets mudam)
2026.set  mlabru  cappi_products: interpolado/sintético/séries sobre produtos,
                  filtro do preset ativo, pending_rows, sequences.preset e
                  ALTER TABLE num sequences antigo

2026.set  mlabru  reescrito: operações de scan/process saíram (21.mvol);
                  contrato de DDL com vol_dbase.py
"""
# < imports >──────────────────────────────────────────────────────────────────────────

# python library
import sqlite3

# pytest
import pytest

# locals
import work.nwc_database as db

# < transações >───────────────────────────────────────────────────────────────────────

class TestTransacoes:

    def test_commit(self, add_volume, query):
        add_volume(1000)

        with db.transaction_write() as ldb:
            ldb.insert_log("CGU", 250, 1000, "x", db.CS_LOG_SUCCESS, "ok")

        assert [(1,)] == query("SELECT COUNT(*) FROM processing_log")

    def test_rollback_em_excecao(self, mem_db, query):
        with pytest.raises(RuntimeError):
            with db.transaction_write() as ldb:
                ldb.insert_log("CGU", 250, 1000, "x", db.CS_LOG_SUCCESS, "ok")
                raise RuntimeError("falha")

        assert [(0,)] == query("SELECT COUNT(*) FROM processing_log")

    def test_chave_unica(self, add_volume, mem_db):
        add_volume(1000)

        with pytest.raises(sqlite3.IntegrityError):
            with db.transaction_write() as ldb:
                ldb.insert_interpolated("CGU", 250, 1000, "nwc250v2", "/x.npy", 0.1, 1.0)

# < operações >────────────────────────────────────────────────────────────────────────

class TestOperacoes:

    def test_get_volume(self, add_volume):
        add_volume(1000)

        with db.transaction() as ldb:
            assert 1000 == ldb.get_volume("CGU", 250, 1000)["timestamp"]
            assert ldb.get_volume("CGU", 400, 1000) is None

    def test_insert_interpolated(self, mem_db, query):
        with db.transaction_write() as ldb:
            ldb.insert_interpolated("CGU", 250, 1000, "nwc250v2", "/c/x.npy", 0.2, 0.8)

        # produto DONE; volumes não é tocado (o interpolado não veio de um .mvol)
        assert [("nwc250v2", "interpolated", 2, "/c/x.npy", 0.2, 0.8)] == query(
            "SELECT preset, origin, status, cappi_path, rain_fraction, valid_fraction "
            "FROM cappi_products")
        assert [(0,)] == query("SELECT COUNT(*) FROM volumes")

    def test_delete_so_sintetico(self, add_volume, query):
        add_volume(1000)
        add_volume(1600, fi_status=db.CI_STATUS_INTERPOLATED)
        add_volume(2200, fi_status=db.CI_STATUS_PREDICTED)

        with db.transaction_write() as ldb:
            assert 0 == ldb.delete_product("CGU", 250, 1000, "nwc250v2")
            assert 0 == ldb.delete_product("CGU", 250, 1600, "nwc400v2")
            assert 1 == ldb.delete_product("CGU", 250, 1600, "nwc250v2")
            assert 1 == ldb.delete_product("CGU", 250, 2200, "nwc250v2")

        assert [(1000,)] == query("SELECT timestamp FROM cappi_products")
        assert [(1000,)] == query("SELECT timestamp FROM volumes")

    def test_series_rows_filtra_status_e_cappi(self, add_volume):
        add_volume(1000)
        add_volume(1600, fi_status=db.CI_STATUS_INTERPOLATED)
        add_volume(2200, fi_status=db.CI_STATUS_NEW)
        add_volume(2800, fi_status=db.CI_STATUS_FAILED)

        with db.transaction() as ldb:
            llst = ldb.series_rows()

        assert [1000, 1600] == [ld["timestamp"] for ld in llst]
        assert isinstance(llst[0], dict)

        # observado: fullpath é o .mvol; interpolado: o próprio CAPPI
        assert "/raw/CGU_250_1000.mvol" == llst[0]["fullpath"]
        assert llst[1]["fullpath"] == llst[1]["cappi_path"]
        assert ["observed", "interpolated"] == [ld["origin"] for ld in llst]

    def test_series_rows_so_preset_ativo(self, add_volume):
        # legado e preset de outro alcance ficam de fora
        add_volume(1000)
        add_volume(1600, fs_preset="nwc250v0")
        add_volume(2200, fs_preset="nwc400v2")
        add_volume(1000, fi_alcance=400, fb_write_npy=False)

        with db.transaction() as ldb:
            llst = ldb.series_rows()

        assert [(250, 1000, "nwc250v2"), (400, 1000, "nwc400v2")] == \
               [(ld["alcance"], ld["timestamp"], ld["preset"]) for ld in llst]

    def test_pending_rows(self, add_volume, mem_db):
        add_volume(1000)                                          # DONE no ativo
        add_volume(1600, fi_status=db.CI_STATUS_NEW)              # sem produto
        add_volume(2200, fi_status=db.CI_STATUS_FAILED)           # FAILED no ativo
        add_volume(2800, fs_preset="nwc250v0")                    # só legado
        add_volume(3400, fi_status=db.CI_STATUS_INTERPOLATED)     # sintético, sem volume
        add_volume(4600, fi_status=db.CI_STATUS_NEW, fi_alcance=999,  # sem preset ativo
                   fs_preset="nwc250v2", fb_write_npy=False)

        # volume com um interpolado na chave: a conversão vai substituí-lo,
        # então continua pendente (e o 21.mvol mantém o .mvol)
        add_volume(5200, fi_status=db.CI_STATUS_NEW)
        with db.transaction_write() as ldb:
            ldb.insert_interpolated("CGU", 250, 5200, "nwc250v2", "/x/CGU_250_5200.npy", 0.1, 0.8)

        # .mvol removido: não há mais o que converter
        add_volume(4000, fi_status=db.CI_STATUS_NEW)
        lconn = sqlite3.connect(mem_db)
        lconn.execute("UPDATE volumes SET has_mvol = 0 WHERE timestamp = 4000")
        lconn.commit()
        lconn.close()

        with db.transaction() as ldb:
            llst = ldb.pending_rows()

        assert [1600, 2800, 5200] == sorted(ld["timestamp"] for ld in llst)

    def test_mvol_ilegivel_nao_pendente_nem_ocupa(self, add_volume, mem_db):
        # .mvol ilegível (volScan: volumes.status FAILED, sem produto): fora
        # de cappi_pending (a lacuna não é adiada, a retenção não o espera) e
        # de occupied_rows (o horário pode ser interpolado)
        add_volume(1600, fi_status=db.CI_STATUS_NEW)
        add_volume(2200, fi_status=db.CI_STATUS_NEW)
        lconn = sqlite3.connect(mem_db)
        lconn.execute("UPDATE volumes SET status = ? WHERE timestamp = 2200",
                      (db.CI_STATUS_FAILED,))
        lconn.commit()
        lconn.close()

        with db.transaction() as ldb:
            assert [1600] == [ld["timestamp"] for ld in ldb.pending_rows()]
            assert [] == ldb.occupied_rows()
            assert [1600] == [ld["timestamp"] for ld in ldb.volumes_to_convert(3, 3600)]

    def test_log_em_iso_utc(self, mem_db, query):
        with db.transaction_write() as ldb:
            ldb.insert_log("CGU", 250, 1000, "x", db.CS_LOG_FAILED, "erro")

        ((ls_created,),) = query("SELECT created_at FROM processing_log")
        assert ls_created.endswith("+00:00")

    def test_replace_sequences(self, mem_db, query):
        lrow = ("CGU", 250, 1, 2, 3, 4, 5, 0, "nwc250v2")

        with db.transaction_write() as ldb:
            ldb.replace_sequences([lrow, lrow])

        with db.transaction_write() as ldb:
            ldb.replace_sequences([lrow])

        assert [(1, "nwc250v2")] == query("SELECT COUNT(*), preset FROM sequences")

# < esquema >──────────────────────────────────────────────────────────────────────────

# -------------------------------------------------------------------------------------
def _schema(fpth_db):
    lconn = sqlite3.connect(fpth_db)

    try:
        return dict(lconn.execute("SELECT name, sql FROM sqlite_master WHERE sql IS NOT NULL"))

    finally:
        lconn.close()

class TestEsquema:

    def test_estagio_recusa_banco_nao_migrado(self, tmp_config):
        import nwcSequences as bs

        # banco existe mas nunca foi migrado (versão 0): o estágio falha logo,
        # sem criar tabela nenhuma
        sqlite3.connect(tmp_config.database).close()

        assert 0 != bs.main([])
        assert {} == _schema(tmp_config.database)

    def test_create_schema_nao_cria_tabelas(self, tmp_config):
        import cls_common.dbase.schema as sc

        sqlite3.connect(tmp_config.database).close()

        with pytest.raises(sc.SchemaVersionError):
            db.create_schema()

    def test_create_schema_cria_a_view_num_banco_migrado(self, tmp_config):
        import cls_common.dbase.schema as sc

        sc.migrate(str(tmp_config.database))
        db.create_schema()

        assert db.CS_VIEW_PENDING in _schema(tmp_config.database)

    def test_view_recriada_quando_presets_mudam(self, mem_db, query, monkeypatch):
        import work.nwc_presets as ps

        monkeypatch.setitem(ps.MDCT_ACTIVE, 250, "nwc250v9")
        db.create_schema()

        ((ls_sql,),) = query("SELECT sql FROM sqlite_master WHERE name = ?", (db.CS_VIEW_PENDING,))
        assert "'nwc250v9'" in ls_sql and "'nwc250v2'" not in ls_sql

    def test_create_schema_idempotente(self, mem_db):
        ldct = _schema(mem_db)
        db.create_schema()
        assert ldct == _schema(mem_db)

    def test_ensure_schema_falha_sem_derrubar(self, tmp_config, tmp_path):
        import dataclasses
        import work.nwc_config as cf

        # diretório no lugar do arquivo do banco
        (tmp_path / "dir.db").mkdir()
        cf.G_CONFIG = dataclasses.replace(tmp_config, database=tmp_path / "dir.db")

        assert db.ensure_schema() is False

# < the end >──────────────────────────────────────────────────────────────────────────
