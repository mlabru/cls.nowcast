# -*- coding: utf-8 -*-
"""
Centro Logístico de Simulação Meteorológica
Copyright (c) 1995-2026, Instituto de Controle do Espaço Aéreo

cp_core
núcleo de geração de CAPPI do nowcast: leitura do .mvol, gridding (único
ponto de chamada a pyart.map.grid_from_radars), extração de nível e
estatísticas.

sem matplotlib -- a apresentação dos .npy fica em nwcCapGen.py.  Os
parâmetros de cada produto (presets) ficam em work/nwc_cappi_cfg.py: aqui só
a mecânica.

fluxo (é o que o nwcConvert faz):
    l_radar = read_radar(mvol)
    ls_cov  = add_coverage_field(l_radar)                 # campo sintético
    l_grid  = grid_radar(l_radar, cfg, (ls_cov,))         # Py-ART gridding
    lnp     = extract_level_coverage(l_grid, cfg.field_name, cfg.z_min_m, -32)

não renomeie o import pyart: os testes substituem cc.pyart.map com mock.

2026.nov  mlabru  código morto removido (nenhum consumidor desde que o
                  visualizador do 21.mvol deixou de importar este módulo):
                  presets CFG_VIEWER e CFG_RAINFLOW, extract_level (substituída
                  por extract_level_coverage), save_cappi (substituída por
                  nwc_atomic_io.save_npy), o leitor "gamic" (GamicReader +
                  to_pyart; os presets usam pyart.aux_io.read_gamic) e, em
                  CappiConfig, os campos que só esses presets usavam: reader,
                  extent_mode "last_gate"/"nominal", altitude_ref "msl",
                  use_radar_origin, resolution_m e constant_roi.  extent_m e
                  shape_xy passam a ser obrigatórios.  Conferido em volumes
                  reais STI-250/STI-400: CAPPI byte a byte igual ao de antes
2026.nov  mlabru  imports cls_common.* (pacote do repo cls.common, via
                  CLS_PYLIB; antes symlinks de diretório)
2026.out  mlabru  limpeza para legibilidade: traços de debug ">> função" e o
                  setLevel do módulo removidos (quem configura o nível é a
                  aplicação), logs com % no lugar de f-string, comentários de
                  ruído removidos; nenhuma mudança de comportamento
2026.set  mlabru  CFG_NOWCAST removido: a conversão (volProcess.py) foi para o
                  nowcast, com presets próprios (nwc_cappi_cfg)
2026.set  mlabru  cobertura x eco: add_coverage_field, grid_radar(ft_extra_fields)
                  e extract_level_coverage (-9999 fora da cobertura, um valor
                  de "sem eco" dentro dela, escolhido pelo consumidor)
2026.set  mlabru  extract_level(fb_nan=False) preenche a máscara com
                  MF_NODATA (-9999) e devolve float32: antes o np.asarray
                  descartava a máscara e expunha o valor guardado por baixo
                  dela (0.0 no Py-ART 2.2.0), então nenhum .npy tinha -9999,
                  "sem cobertura" virava 0 dBZ e valid_fraction era sempre 1.0
2026.set  mlabru  initial version (Linux/Python) -- extraído de
                  rd_radar.generate_grid/_load_radar, cappi.py e
                  nc_process_volume.py
"""
# < imports >──────────────────────────────────────────────────────────────────────────

# python library
from __future__ import annotations

import dataclasses
import logging
import pathlib

# numPy
import numpy as np

# ARM Py-ART
import pyart

# < logging >──────────────────────────────────────────────────────────────────────────

M_LOG = logging.getLogger(__name__)

# < constantes >─────────────────────────────────────────────────────────────────────

# valor gravado por extract_level_coverage nos pontos fora da cobertura
# (o mesmo de nwc_presets.MF_NODATA)
MF_NODATA = -9999.0

# campo sintético de cobertura (add_coverage_field): 1 em todo gate, sem
# máscara.  Gridado junto com a refletividade, marca onde o feixe alcança
# o nível -- a refletividade sozinha não distingue "fora do alcance" de
# "sem eco", porque o Py-ART mascara também os gates abaixo do limiar
CS_COVERAGE_FIELD = "cappi_coverage"

# < CappiConfig >----------------------------------------------------------------------

@dataclasses.dataclass(frozen=True, kw_only=True)
class CappiConfig:
    """
    parâmetros de gridding do CAPPI.  Grade centrada no radar, ±extent_m em
    X e Y, com shape_xy pontos; eixo Z relativo ao radar.

    os opcionais (gridding_algo, roi_func, min_radius) só são repassados a
    grid_from_radars quando não são None (None = default do Py-ART)
    """
    # extensão horizontal (±m em X e Y) e pontos em (Y, X)
    extent_m: float
    shape_xy: tuple[int, int]

    # campo a interpolar
    field_name: str = "DBZH"

    # eixo Z (m acima do radar): de z_min_m a z_max_m em n_levels níveis
    z_min_m: float = 3000.0
    z_max_m: float = 3000.0
    n_levels: int = 1

    # função de peso
    weighting_function: str = "Barnes"
    # opcionais (None = não repassa, usa o default do Py-ART)
    gridding_algo: str | None = None
    roi_func: str | None = None
    min_radius: float | None = None

    # ---------------------------------------------------------------------------------
    def __post_init__(self) -> None:
        """
        valida os parâmetros
        """
        if self.extent_m <= 0:
            raise ValueError(f"extent_m deve ser > 0, recebido {self.extent_m}")

        if len(self.shape_xy) != 2 or min(self.shape_xy) < 1:
            raise ValueError(f"shape_xy inválido: {self.shape_xy!r}")

        if self.n_levels < 1:
            raise ValueError(f"n_levels deve ser >= 1, recebido {self.n_levels}")

# -------------------------------------------------------------------------------------
def add_coverage_field(fradar: pyart.core.Radar) -> str:
    """
    acrescenta ao radar o campo CS_COVERAGE_FIELD (1 em todo gate, sem
    máscara), para ser gridado junto com a refletividade (grid_radar,
    ft_extra_fields) e separar cobertura de eco (extract_level_coverage)

    :returns: nome do campo
    """

    fradar.add_field(CS_COVERAGE_FIELD,
                     {"data": np.ma.array(np.ones((fradar.nrays, fradar.ngates), dtype=np.float32),
                                          mask=False),
                      "_FillValue": MF_NODATA},
                     replace_existing=True)

    return CS_COVERAGE_FIELD

# -------------------------------------------------------------------------------------
def compute_statistics(fnp_cappi: np.ndarray) -> tuple[float, float]:
    """
    calcula estatísticas simples do CAPPI para armazenamento no banco.

    :param fnp_cappi: array numpy com os valores de refletividade

    :returns: rain_fraction:  fração de pixels com refletividade > 0
              valid_fraction: fração de pixels com valor finito (não-NaN/inf)
    """

    # máscara de valores válidos (finitos)
    lnp_valid = np.isfinite(fnp_cappi)
    lv_valid_fraction = lnp_valid.mean()

    # máscara de pixels com chuva (válido e positivo)
    lnp_rain = np.logical_and(lnp_valid, fnp_cappi > 0.0)
    lv_rain_fraction = lnp_rain.mean()

    return lv_rain_fraction, lv_valid_fraction

# -------------------------------------------------------------------------------------
def extract_level_coverage(fgrid_art: pyart.core.Grid, fs_field: str, ff_alt_m: float,
                           ff_no_echo: float) -> np.ndarray:
    """
    nível horizontal com três estados, usando o campo CS_COVERAGE_FIELD
    gridado junto (add_coverage_field + grid_radar(ft_extra_fields)):

      - fora da cobertura (coverage mascarado)       -> MF_NODATA (-9999)
      - na cobertura, refletividade mascarada        -> ff_no_echo
      - na cobertura, com refletividade              -> o valor

    a máscara é preenchida explicitamente: o valor guardado por baixo dela
    não é o _FillValue do campo (no Py-ART 2.2.0 o grid guarda 0.0), e um
    np.asarray direto o expunha como se fosse eco de 0 dBZ

    :param ff_no_echo: valor de "coberto, sem eco" (decisão do consumidor)

    :returns: float32 2D (Y, X)
    """

    # índice do nível (o mesmo para os dois campos: mesma grade)
    li_level = resolve_level(fgrid_art, ff_alt_m)

    l_refl = np.ma.asarray(fgrid_art.fields[fs_field]["data"])[li_level]
    l_cov = np.ma.asarray(fgrid_art.fields[CS_COVERAGE_FIELD]["data"])[li_level]

    lnp_covered = ~np.ma.getmaskarray(l_cov)

    # dentro da cobertura: eco ou "sem eco"; fora: sem dado
    lnp_out = np.where(lnp_covered, np.ma.filled(l_refl, ff_no_echo), MF_NODATA)

    return np.asarray(lnp_out, dtype=np.float32)

# -------------------------------------------------------------------------------------
def grid_radar(fradar: pyart.core.Radar, fcfg: CappiConfig,
               ft_extra_fields: tuple = ()) -> pyart.core.Grid:
    """
    interpola o volume polar do radar em uma grade cartesiana, conforme
    fcfg -- único ponto de chamada a pyart.map.grid_from_radars.

    sem grid_origin: com um único radar o Py-ART usa a posição dele como
    origem.

    :param fradar: pyart.core.Radar
    :param fcfg: parâmetros de gridding (presets em work/nwc_cappi_cfg)
    :param ft_extra_fields: campos a gridar junto com fcfg.field_name, na
                            mesma chamada e com os mesmos parâmetros (ex.:
                            CS_COVERAGE_FIELD)

    :returns: pyart.core.Grid com o campo fcfg.field_name (e os extras)
              interpolado
    """

    lf_extent = float(fcfg.extent_m)

    # eixo Z relativo à origem do grid (o radar)
    lt_z_limits = (fcfg.z_min_m, fcfg.z_max_m)

    # limites horizontais simétricos ao redor do radar
    lt_xy_limits = (-lf_extent, lf_extent)

    # argumentos obrigatórios
    ldct_kwargs = {"grid_shape": (fcfg.n_levels,) + tuple(fcfg.shape_xy),
                   "grid_limits": (lt_z_limits, lt_xy_limits, lt_xy_limits),
                   "fields": [fcfg.field_name, *ft_extra_fields],
                   "weighting_function": fcfg.weighting_function}

    # opcionais: só repassa o que o preset define
    for ls_key in ("gridding_algo", "roi_func", "min_radius"):
        lv_value = getattr(fcfg, ls_key)

        if lv_value is not None:
            ldct_kwargs[ls_key] = lv_value

    M_LOG.info("[+] gridding: shape=%s  z=%s  extent=±%.0f km  campo=%s",
               ldct_kwargs["grid_shape"], lt_z_limits, lf_extent / 1000, fcfg.field_name)

    # gera a grade
    return pyart.map.grid_from_radars((fradar,), **ldct_kwargs)

# -------------------------------------------------------------------------------------
def read_radar(fpth_file: str | pathlib.Path) -> pyart.core.Radar:
    """
    lê um volume GAMIC HDF5 (.mvol) com todos os campos: read_gamic, com
    fallback para o leitor genérico pyart.io.read

    :param fpth_file: caminho do arquivo .mvol

    :raises RuntimeError: se nenhum leitor Py-ART conseguir abrir o arquivo
    """

    # converte para Path
    fpth_file = pathlib.Path(fpth_file)

    try:
        # leitor otimizado para GAMIC HDF5
        l_radar = pyart.aux_io.read_gamic(str(fpth_file))
        M_LOG.debug("[+] arquivo lido via read_gamic: %s", fpth_file.name)
        return l_radar

    # em caso de erro,...
    except Exception as l_err:
        M_LOG.warning("[!] read_gamic falhou (%s); tentando leitor genérico...", l_err)

    try:
        # leitor genérico — detecta o formato automaticamente
        l_radar = pyart.io.read(str(fpth_file))
        M_LOG.debug("[+] arquivo lido via pyart.io.read")
        return l_radar

    # em caso de erro,...
    except Exception as l_err2:
        # monta a mensagem
        ls_msg = (f"não foi possível ler '{fpth_file.name}' "
                  f"com nenhum leitor Py-ART: {l_err2}")
        M_LOG.error("[x] %s", ls_msg)
        raise RuntimeError(ls_msg) from l_err2

# -------------------------------------------------------------------------------------
def resolve_level(fgrid_art: pyart.core.Grid, ff_alt_m: float) -> int:
    """
    localiza o índice Z no grid Py-ART mais próximo da altitude solicitada.

    :param fgrid_art: grid Py-ART (pyart.core.Grid)
    :param ff_alt_m: altitude desejada em metros

    :returns: índice Z válido (clampado a [0, nz - 1])
    """
    # coordenadas Z reais do grid (metros, relativas à origem do grid)
    lnp_z = fgrid_art.z["data"]

    # índice do nível com menor distância à altitude solicitada
    li_level = int(np.argmin(np.abs(lnp_z - ff_alt_m)))

    # garante que o índice está dentro dos limites (defesa extra)
    return int(np.clip(li_level, 0, len(lnp_z) - 1))

# < the end >──────────────────────────────────────────────────────────────────────────
