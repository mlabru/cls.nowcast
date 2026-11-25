# -*- coding: utf-8 -*-
"""
Centro Logístico de Simulação Meteorológica
Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo

test_nwc_check
testes do nwc_check.sh (verificador externo dos heartbeats do
nwc_convert.sh e do nwc_interpol.sh), no padrão do test_vol_check.py do
21.mvol: heartbeats escritos à mão em <tmp>, o script rodado de verdade.

2026.nov  mlabru  initial version (Linux/Python)
"""
# < imports >──────────────────────────────────────────────────────────────────────────

# python library
import os
import pathlib
import shutil
import subprocess
import time

# pytest
import pytest

# < helpers >──────────────────────────────────────────────────────────────────────────

# raiz do projeto (onde está nwc_check.sh)
MPTH_ROOT = pathlib.Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash indisponível")

# -------------------------------------------------------------------------------------
def _ok_file(fpth_tmp: pathlib.Path, fs_name: str) -> pathlib.Path:
    """
    heartbeat <fs_name>.ok em NWC_PATH/data/state
    """
    # ok
    return fpth_tmp / "nowcast" / "data" / "state" / f"{fs_name}.ok"

# -------------------------------------------------------------------------------------
def _heartbeat(fpth_tmp: pathlib.Path, fs_name: str, fi_age_s: int) -> None:
    """
    grava um heartbeat com fi_age_s segundos de idade
    """
    lpth = _ok_file(fpth_tmp, fs_name)
    lpth.parent.mkdir(parents=True, exist_ok=True)
    lpth.write_text(f"{int(time.time()) - fi_age_s} 2026-11-19T00:00:00Z\n")

# -------------------------------------------------------------------------------------
def _check(fpth_tmp: pathlib.Path, **kwargs) -> subprocess.CompletedProcess:
    """
    roda o nwc_check.sh com NWC_PATH em <tmp>/nowcast
    """
    ldct_env = {ls: lv for ls, lv in os.environ.items() if not ls.startswith(("NWC_", "MET_"))}
    ldct_env.update({"NWC_PATH": str(fpth_tmp / "nowcast"), "HOME": str(fpth_tmp)})
    ldct_env.update(kwargs)

    # ok
    return subprocess.run(["bash", str(MPTH_ROOT / "nwc_check.sh")], capture_output=True,
                          text=True, env=ldct_env)

# < testes >───────────────────────────────────────────────────────────────────────────

def test_sem_heartbeat_e_unknown(tmp_path):
    lproc = _check(tmp_path)

    assert 3 == lproc.returncode, lproc.stderr
    assert lproc.stdout.startswith("UNKNOWN: nwc_convert sem heartbeat")

# ─────────────────────────────────────────────────────────────────────────────────────
def test_recentes_e_ok(tmp_path):
    _heartbeat(tmp_path, "nwc_convert", 60)
    _heartbeat(tmp_path, "nwc_interpol", 120)

    lproc = _check(tmp_path)

    assert 0 == lproc.returncode, lproc.stdout + lproc.stderr
    assert "OK: nwc_convert ok há 1 min; nwc_interpol ok há 2 min\n" == lproc.stdout

# ─────────────────────────────────────────────────────────────────────────────────────
def test_atrasado_e_critical_e_vence_unknown(tmp_path):
    # limite padrão: 60 min
    _heartbeat(tmp_path, "nwc_interpol", 61 * 60)

    lproc = _check(tmp_path)

    assert 2 == lproc.returncode
    assert lproc.stdout.startswith("CRITICAL:")
    assert "nwc_convert sem heartbeat" in lproc.stdout
    assert "nwc_interpol sem sucesso há 61 min (máx 60" in lproc.stdout

# ─────────────────────────────────────────────────────────────────────────────────────
def test_limite_configuravel(tmp_path):
    _heartbeat(tmp_path, "nwc_convert", 61 * 60)
    _heartbeat(tmp_path, "nwc_interpol", 60)

    assert 2 == _check(tmp_path).returncode
    assert 0 == _check(tmp_path, NWC_CHECK_MAX_AGE_MIN="90").returncode

# ─────────────────────────────────────────────────────────────────────────────────────
def test_heartbeat_ilegivel_e_unknown(tmp_path):
    _heartbeat(tmp_path, "nwc_interpol", 60)
    lpth = _ok_file(tmp_path, "nwc_convert")
    lpth.parent.mkdir(parents=True, exist_ok=True)
    lpth.write_text("lixo\n")

    lproc = _check(tmp_path)

    assert 3 == lproc.returncode
    assert "nwc_convert sem heartbeat" in lproc.stdout

# ─────────────────────────────────────────────────────────────────────────────────────
def test_heartbeat_do_script_e_aceito_pelo_check(tmp_path):
    # o arquivo que cls_heartbeat grava é o que cls_check_heartbeat lê
    lproc = subprocess.run(["bash", "-c",
                            f'NWC_CHECK_NO_MAIN=true; source "{MPTH_ROOT}/nwc_check.sh"; '
                            'cls_heartbeat "$NWC_CONVERT_OK_FILE"; cls_heartbeat "$NWC_INTERPOL_OK_FILE"'],
                           capture_output=True, text=True,
                           env={**os.environ, "NWC_PATH": str(tmp_path / "nowcast")})
    assert 0 == lproc.returncode, lproc.stderr

    lproc = _check(tmp_path)

    assert 0 == lproc.returncode, lproc.stdout + lproc.stderr
    assert lproc.stdout.startswith("OK:")

# < the end >──────────────────────────────────────────────────────────────────────────
