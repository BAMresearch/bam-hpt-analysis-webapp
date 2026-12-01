"""Unit / condition / profile configuration loaded from flask_app/config/.

Source of truth for guideline setpoints and unit parameters (B1).
Private BAM profiles live under config/profiles/local/ (gitignored).
"""
from __future__ import annotations

import fnmatch
import json
import math
import os
import re
import warnings
from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple

CLIMATES = ('Average', 'Warmer', 'Colder')
APPLICATIONS = ('LT', 'MT', 'HT')
CONDITION_LETTERS = ('E', 'A', 'F', 'B', 'C', 'D', 'G')

_CLIMATE_ALIASES = {
    'average': 'Average',
    'avg': 'Average',
    'warmer': 'Warmer',
    'colder': 'Colder',
}
_APPLICATION_ALIASES = {
    'lt': 'LT',
    'low': 'LT',
    'low-temperature': 'LT',
    'mt': 'MT',
    'medium': 'MT',
    'medium-temperature': 'MT',
    'ht': 'HT',
    'high': 'HT',
    'high-temperature': 'HT',
}

_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_CONFIG_DIR = os.path.join(_APP_DIR, 'config')

_condition_sets_cache: Optional[Dict[str, Any]] = None
_profiles_cache: Optional[Dict[str, Dict[str, Any]]] = None
_profiles_cache_fingerprint: Optional[Tuple[Tuple[str, float], ...]] = None
_unit_types_cache: Optional[Dict[str, Any]] = None
_checks_cache: Optional[Dict[str, Any]] = None


def config_dir() -> str:
    return _CONFIG_DIR


def _read_json(path: str, default: Any = None) -> Any:
    if not os.path.isfile(path):
        return default
    with open(path, 'r', encoding='utf-8') as fh:
        return json.load(fh)


def _write_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write('\n')


def reload_all() -> None:
    global _condition_sets_cache, _profiles_cache, _profiles_cache_fingerprint
    global _unit_types_cache, _checks_cache
    _condition_sets_cache = None
    _profiles_cache = None
    _profiles_cache_fingerprint = None
    _unit_types_cache = None
    _checks_cache = None


# --- Condition sets ---------------------------------------------------------

def condition_sets_path() -> str:
    return os.path.join(_CONFIG_DIR, 'condition_sets.json')


def load_condition_sets_document() -> Dict[str, Any]:
    global _condition_sets_cache
    if _condition_sets_cache is None:
        data = _read_json(condition_sets_path(), default={})
        if not isinstance(data, dict):
            data = {}
        _condition_sets_cache = data
    return _condition_sets_cache


def save_condition_sets_document(data: Dict[str, Any]) -> None:
    _write_json(condition_sets_path(), data)
    reload_all()


def _resolve_condition_set_id(raw_id: str) -> str:
    """Resolve legacy condition-set IDs via the aliases stored in each set."""
    doc = load_condition_sets_document()
    sets = doc.get('condition_sets') or {}
    if raw_id in sets:
        return raw_id
    for cid, cs in sets.items():
        for alias in (cs.get('aliases') or []):
            if str(alias) == raw_id:
                return cid
    return raw_id


def get_default_condition_set_id() -> str:
    doc = load_condition_sets_document()
    raw = str(doc.get('default_condition_set_id') or 'ecodesign_heating')
    return _resolve_condition_set_id(raw)


COOLING_CONDITION_SET_ID = 'ecodesign_cooling_fan_coil'
# Cooling at 18 °C outlet. Only letter A exists. Never inferred from data:
# a row is on this set only when its condition_set_id says so.
COOLING_18_CONDITION_SET_ID = 'ecodesign_cooling_18'
COOLING_CONDITION_SET_IDS = (COOLING_CONDITION_SET_ID, COOLING_18_CONDITION_SET_ID)


def condition_set_id_for_duty(duty: Any) -> str:
    """Condition set for a Plotdaten ``duty`` value.

    ``cooling`` (any case, surrounding spaces ignored) is the fan-coil cooling
    set. Anything else, including empty or missing, is the default heating set.
    """
    s = '' if duty is None else str(duty).strip().lower()
    if s == 'cooling':
        return COOLING_CONDITION_SET_ID
    return get_default_condition_set_id()


def is_cooling_condition_set(condition_set_id: Optional[str]) -> bool:
    """True for either cooling set (fan coil or 18 °C outlet). Only flow is scored, against a fixed cooling flow."""
    if condition_set_id is None:
        return False
    return _resolve_condition_set_id(str(condition_set_id).strip()) in COOLING_CONDITION_SET_IDS


def is_cooling_18_condition_set(condition_set_id: Optional[str]) -> bool:
    """True only for the 18 °C outlet cooling set."""
    if condition_set_id is None:
        return False
    return _resolve_condition_set_id(str(condition_set_id).strip()) == COOLING_18_CONDITION_SET_ID


def get_condition_set(condition_set_id: Optional[str] = None) -> Dict[str, Any]:
    doc = load_condition_sets_document()
    sets = doc.get('condition_sets') or {}
    cid = condition_set_id or get_default_condition_set_id()
    cid = _resolve_condition_set_id(cid)
    cs = sets.get(cid)
    if not cs:
        if sets:
            cid = next(iter(sets))
            cs = sets[cid]
        else:
            return {'id': cid, 'conditions': {}}
    out = deepcopy(cs)
    out['id'] = cid
    return out


def normalize_climate(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    return _CLIMATE_ALIASES.get(s.lower()) or (s if s in CLIMATES else None)


def normalize_application(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    return _APPLICATION_ALIASES.get(s.lower()) or (s.upper() if s.upper() in APPLICATIONS else None)


def condition_letter(test_condition: Optional[str]) -> Optional[str]:
    """Extract A–G from 'A', 'A real BUH' etc."""
    if test_condition is None:
        return None
    s = str(test_condition).strip()
    if not s:
        return None
    first = s[0].upper()
    if first in CONDITION_LETTERS:
        return first
    m = re.search(r'(?:^|[\s_\-])([A-Ga-g])(?:[\s_\-]|$)', s)
    return m.group(1).upper() if m else None


def get_default_climate(condition_set_id: Optional[str] = None) -> str:
    doc = load_condition_sets_document()
    cs = get_condition_set(condition_set_id)
    defaults = cs.get('defaults') or {}
    return (
        normalize_climate(defaults.get('climate'))
        or normalize_climate(doc.get('default_climate'))
        or 'Average'
    )


def get_default_application(condition_set_id: Optional[str] = None) -> str:
    doc = load_condition_sets_document()
    cs = get_condition_set(condition_set_id)
    defaults = cs.get('defaults') or {}
    return (
        normalize_application(defaults.get('application'))
        or normalize_application(doc.get('default_application'))
        or 'MT'
    )


def conditions_are_nested(conditions: Any) -> bool:
    """True if conditions is climate → application → letter → {tdb_set, ...}."""
    if not isinstance(conditions, dict) or not conditions:
        return False
    first = next(iter(conditions.values()))
    if not isinstance(first, dict):
        return False
    if 'tdb_set' in first or 'tsup_set' in first or 'tmean_set' in first:
        return False
    return True


def get_condition_map(condition_set_id: Optional[str] = None,
                      climate: Optional[str] = None,
                      application: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Letter → {tdb_set, tsup_set, tmean_set} for one climate × application slice.

    Flat legacy maps are returned as-is. Nested maps default to Average / MT.
    """
    cs = get_condition_set(condition_set_id)
    conditions = cs.get('conditions') or {}
    if not isinstance(conditions, dict):
        return {}
    if not conditions_are_nested(conditions):
        return deepcopy(conditions)
    clim = normalize_climate(climate) or get_default_climate(condition_set_id)
    app = normalize_application(application) or get_default_application(condition_set_id)
    slice_ = (conditions.get(clim) or {}).get(app) or {}
    return deepcopy(slice_) if isinstance(slice_, dict) else {}


def get_tdb_setpoints(condition_set_id: Optional[str] = None,
                      climate: Optional[str] = None,
                      application: Optional[str] = None) -> Dict[str, float]:
    """Outdoor dry-bulb by letter.

    With climate/application: that slice. Otherwise union of all nested slices
    (tdb is the same for a given letter) so G/E/F remain available for bands.
    """
    cs = get_condition_set(condition_set_id)
    conditions = cs.get('conditions') or {}
    if climate is not None or application is not None:
        cmap = get_condition_map(condition_set_id, climate=climate, application=application)
        return {
            letter: float(vals['tdb_set'])
            for letter, vals in cmap.items()
            if isinstance(vals, dict) and vals.get('tdb_set') is not None
        }
    if not conditions_are_nested(conditions):
        return {
            letter: float(vals['tdb_set'])
            for letter, vals in conditions.items()
            if isinstance(vals, dict) and vals.get('tdb_set') is not None
        }
    out: Dict[str, float] = {}
    # Prefer default slice, then fill letters from other climates (e.g. G).
    for clim in (get_default_climate(condition_set_id),) + tuple(
        c for c in CLIMATES if c != get_default_climate(condition_set_id)
    ):
        for app in APPLICATIONS:
            slice_ = (conditions.get(clim) or {}).get(app) or {}
            if not isinstance(slice_, dict):
                continue
            for letter, vals in slice_.items():
                if letter in out or not isinstance(vals, dict) or vals.get('tdb_set') is None:
                    continue
                out[letter] = float(vals['tdb_set'])
    return out


def get_tsup_setpoints(condition_set_id: Optional[str] = None,
                       climate: Optional[str] = None,
                       application: Optional[str] = None) -> Dict[str, float]:
    cmap = get_condition_map(condition_set_id, climate=climate, application=application)
    return {
        letter: float(vals['tsup_set'])
        for letter, vals in cmap.items()
        if isinstance(vals, dict) and vals.get('tsup_set') is not None
    }


def get_tmean_setpoints(condition_set_id: Optional[str] = None,
                        climate: Optional[str] = None,
                        application: Optional[str] = None) -> Dict[str, float]:
    cmap = get_condition_map(condition_set_id, climate=climate, application=application)
    return {
        letter: float(vals['tmean_set'])
        for letter, vals in cmap.items()
        if isinstance(vals, dict) and vals.get('tmean_set') is not None
    }


def get_tdb_setpoint_for(test_condition: Optional[str],
                         condition_set_id: Optional[str] = None,
                         climate: Optional[str] = None,
                         application: Optional[str] = None) -> Optional[float]:
    mapping = get_tdb_setpoints(condition_set_id, climate=climate, application=application)
    letter = condition_letter(test_condition)
    if letter and letter in mapping:
        return mapping[letter]
    return None


def get_tsup_setpoint_for(test_condition: Optional[str],
                          condition_set_id: Optional[str] = None,
                          file_name: Optional[str] = None,
                          climate: Optional[str] = None,
                          application: Optional[str] = None) -> Optional[float]:
    """Leaving-water setpoint for a condition letter. file_name kept for API compatibility."""
    mapping = get_tsup_setpoints(condition_set_id, climate=climate, application=application)
    letter = condition_letter(test_condition)
    if letter and letter in mapping:
        return mapping[letter]
    return None


def get_tmean_setpoint_for(test_condition: Optional[str],
                           condition_set_id: Optional[str] = None,
                           climate: Optional[str] = None,
                           application: Optional[str] = None) -> Optional[float]:
    """Table 3 mean-water setpoint (variable-flow target) for a condition letter."""
    mapping = get_tmean_setpoints(condition_set_id, climate=climate, application=application)
    letter = condition_letter(test_condition)
    if letter and letter in mapping:
        return mapping[letter]
    return None


def resolve_climate_application(climate: Optional[str] = None,
                                application: Optional[str] = None,
                                profile: Optional[Dict[str, Any]] = None,
                                condition_set_id: Optional[str] = None) -> Tuple[str, str]:
    """Entry value, else profile default, else condition-set default (Average / MT)."""
    clim = normalize_climate(climate)
    app = normalize_application(application)
    if profile:
        clim = clim or normalize_climate(profile.get('default_climate'))
        app = app or normalize_application(profile.get('default_application'))
    clim = clim or get_default_climate(condition_set_id)
    app = app or get_default_application(condition_set_id)
    return clim, app


# --- Typed values per application ------------------------------------------
# One profile is one unit. These keys hold a value typed for one application.
# Heating (capacity, flow type, flow, pressure): an LT or HT row reads only its
# own key, and an empty one means no setpoint for that check. An MT row, and a
# row with no application, reads only the single keys pdesign_kw, flow_type,
# flow_set_value and dp_set_bar (the profile form's MT inputs); the retired
# pdesign_mt_kw / flow_type_mt / flow_set_mt / dp_set_mt_bar are never read.
# The water-to-water source (flow type, flow, pressure) follows the same rule:
# LT / HT read only their own keys; MT and no application read only the single
# source_flow_type, source_flow_set_value and dp_source_set_bar. The retired
# source_flow_type_mt / source_flow_set_mt / dp_source_mt_bar are never read.
# These resolvers derive nothing; a
# flow computed from an application capacity is a separate, last fallback
# (computed_heating_flow_set). A source flow is never computed.

PDESIGN_APP_KEYS = {'LT': 'pdesign_lt_kw', 'MT': 'pdesign_kw', 'HT': 'pdesign_ht_kw'}
FLOW_SET_APP_KEYS = {'LT': 'flow_set_lt', 'MT': 'flow_set_value', 'HT': 'flow_set_ht'}
FLOW_TYPE_APP_KEYS = {'LT': 'flow_type_lt', 'MT': 'flow_type', 'HT': 'flow_type_ht'}
DP_SET_APP_KEYS = {'LT': 'dp_set_lt_bar', 'MT': 'dp_set_bar', 'HT': 'dp_set_ht_bar'}
# The single heating keys: the MT column (and a row with no application). The
# same keys as the MT entries above.
HEATING_SINGLE_KEYS = {'pdesign': 'pdesign_kw', 'flow_type': 'flow_type',
                       'flow_set': 'flow_set_value', 'dp_set': 'dp_set_bar'}
# Retired MT heating keys: never read; the profile save route removes them.
RETIRED_HEATING_MT_KEYS = ('pdesign_mt_kw', 'flow_type_mt', 'flow_set_mt', 'dp_set_mt_bar')
HEATING_FLOW_TYPES = ('volume', 'mass')
SOURCE_FLOW_APP_KEYS = {'LT': 'source_flow_set_lt', 'MT': 'source_flow_set_value',
                        'HT': 'source_flow_set_ht'}
SOURCE_FLOW_TYPE_APP_KEYS = {'LT': 'source_flow_type_lt', 'MT': 'source_flow_type',
                             'HT': 'source_flow_type_ht'}
DP_SOURCE_APP_KEYS = {'LT': 'dp_source_lt_bar', 'MT': 'dp_source_set_bar', 'HT': 'dp_source_ht_bar'}
# The single source keys: the MT column (and a row with no application). The
# same keys as the MT entries above; the profile form's MT source inputs.
SOURCE_SINGLE_KEYS = {'flow_type': 'source_flow_type', 'flow_set': 'source_flow_set_value',
                      'dp_set': 'dp_source_set_bar'}
# Retired MT source keys: never read; the profile save route removes them.
RETIRED_SOURCE_MT_KEYS = ('source_flow_type_mt', 'source_flow_set_mt', 'dp_source_mt_bar')
# Air-to-water cooling is shown as two columns. LT is the fan-coil set
# (ecodesign_cooling_fan_coil): pdesignc_kw, cooling_flow_type,
# cooling_flow_set_value, dp_cooling_set_bar. HT is the 18 °C outlet set
# (ecodesign_cooling_18): the four keys below, read only for a row on that set.
# An empty HT key means no value: it never falls back to an LT key.
COOLING_18_KEYS = ('pdesignc_18_kw', 'cooling_flow_set_18')
COOLING_FLOW_TYPE_HT_KEY = 'cooling_flow_type_ht'
DP_COOLING_HT_SET_KEY = 'dp_cooling_ht_bar'
COOLING_HT_PROFILE_KEYS = ('pdesignc_18_kw', COOLING_FLOW_TYPE_HT_KEY,
                           'cooling_flow_set_18', DP_COOLING_HT_SET_KEY)
APPLICATION_PROFILE_KEYS = (tuple(PDESIGN_APP_KEYS.values()) + tuple(FLOW_SET_APP_KEYS.values())
                            + tuple(SOURCE_FLOW_APP_KEYS.values()) + COOLING_18_KEYS)


def application_value(profile: Optional[Dict[str, Any]], keys: Dict[str, str],
                      application: Optional[str]) -> Optional[Any]:
    """The value typed for ``application`` under ``keys``, or None when empty.

    None means the caller uses its single value. An unknown or empty
    application also gives None.
    """
    app = normalize_application(application)
    if not profile or not app or app not in keys:
        return None
    raw = profile.get(keys[app])
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    return raw


def heating_application(application: Optional[str]) -> str:
    """'LT' or 'HT' for such a row; 'MT' for MT, an empty or an unknown one."""
    app = normalize_application(application)
    return app if app in ('LT', 'HT') else 'MT'


def heating_app_value(profile: Optional[Dict[str, Any]], keys: Dict[str, str],
                      single_key: str, application: Optional[str]) -> Optional[Any]:
    """The heating value an ``application`` row reads, or None.

    LT / HT: only ``keys[app]``; empty is None (no setpoint, no fallback).
    MT and no application: ``keys['MT']``, else ``single_key``. For heating
    and the water-to-water source the two are the same single key
    (pdesign_kw, flow_type, flow_set_value, source_flow_type,
    source_flow_set_value), so MT reads only that.
    """
    if not profile:
        return None
    app = heating_application(application)
    use_single = app == 'MT' and single_key != keys[app]
    for key in ((keys[app], single_key) if use_single else (keys[app],)):
        raw = profile.get(key)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        return raw
    return None


def heating_app_own_only(profile: Optional[Dict[str, Any]], application: Optional[str]) -> bool:
    """True for an LT / HT row of a resolved profile: nothing but its own keys.

    Such a row falls back neither to the single keys, nor to hp_design, nor to
    the row's stored Deviations flow set.
    """
    return bool(profile) and heating_application(application) in ('LT', 'HT')


def resolve_heating_flow_type(profile: Optional[Dict[str, Any]],
                              application: Optional[str]) -> Optional[str]:
    """'volume' / 'mass' for the row's application (see heating_app_value), or None."""
    raw = heating_app_value(profile, FLOW_TYPE_APP_KEYS, HEATING_SINGLE_KEYS['flow_type'],
                            application)
    ft = str(raw or '').strip().lower()
    return ft if ft in HEATING_FLOW_TYPES else None


# --- Water-to-water heating source -----------------------------------------

SOURCE_FLOW_MODES = ('fixed', 'variable')
SOURCE_FLOW_TYPES = ('volume', 'mass')


def _is_water_water(profile: Optional[Dict[str, Any]]) -> bool:
    return str((profile or {}).get('unit_type') or '').strip().lower() == 'water_water'


def get_water_water_source_block(profile: Optional[Dict[str, Any]],
                                 condition_set_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Source block of the condition set, only for a water_water profile.

    It sits beside the climate × application × letter grid, not inside it.
    """
    if not _is_water_water(profile):
        return None
    block = get_condition_set(condition_set_id).get('water_water_source')
    if not isinstance(block, dict):
        return None
    allowed = block.get('unit_types')
    if allowed is not None and 'water_water' not in [str(t) for t in allowed]:
        return None
    return block


def get_source_inlet_setpoint(profile: Optional[Dict[str, Any]],
                              condition_set_id: Optional[str] = None) -> Optional[float]:
    """Source inlet °C (same for every heating letter); None unless water_water."""
    block = get_water_water_source_block(profile, condition_set_id)
    if block is None or block.get('t_in_source_set') is None:
        return None
    return float(block['t_in_source_set'])


def get_source_variable_delta_t(profile: Optional[Dict[str, Any]],
                                condition_set_id: Optional[str] = None) -> Optional[float]:
    """Source inlet − outlet difference (K) for variable source flow; None unless water_water."""
    block = get_water_water_source_block(profile, condition_set_id)
    if block is None or block.get('delta_T_variable_source_flow') is None:
        return None
    return float(block['delta_T_variable_source_flow'])


def resolve_source_flow(profile: Optional[Dict[str, Any]],
                        application: Optional[str] = None) -> Dict[str, Any]:
    """Source flow setting from the profile's source_flow_* keys.

    Returns {mode, flow_type, flow_set_value}. mode is 'fixed', 'variable' or None
    (not set). Only fixed mode carries a type and a value, either of which may be
    None. Never reads the sink flow_type / flow_set_value.

    ``application`` is the row's LT / MT / HT. Type and flow are each read like
    heating (``heating_app_value``): LT / HT read only ``source_flow_type_<app>``
    and ``source_flow_set_<app>``, and an empty one is no setpoint. MT and no
    application read only the single ``source_flow_type`` /
    ``source_flow_set_value`` (never the retired ``_mt`` keys). Nothing is
    calculated.
    """
    out: Dict[str, Any] = {'mode': None, 'flow_type': None, 'flow_set_value': None}
    if not _is_water_water(profile):
        return out
    mode = str(profile.get('source_flow_mode') or '').strip().lower()
    if mode not in SOURCE_FLOW_MODES:
        return out
    out['mode'] = mode
    if mode == 'fixed':
        ft = str(heating_app_value(profile, SOURCE_FLOW_TYPE_APP_KEYS,
                                   SOURCE_SINGLE_KEYS['flow_type'], application)
                 or '').strip().lower()
        out['flow_type'] = ft if ft in SOURCE_FLOW_TYPES else None
        fv = heating_app_value(profile, SOURCE_FLOW_APP_KEYS,
                               SOURCE_SINGLE_KEYS['flow_set'], application)
        out['flow_set_value'] = float(fv) if fv not in (None, '') else None
    return out


# --- Air-to-water cooling design (flow scored when fixed) ------------------

COOLING_FLOW_MODES = ('fixed', 'variable', 'per_test')
COOLING_FLOW_TYPES = ('volume', 'mass')
# Row flow labels that mean variable flow under per_test (same rule as heating).
VARIABLE_FLOW_LABELS = ('var', 'variable')


def cooling_row_flow_mode(profile: Optional[Dict[str, Any]],
                          flow_config: Any = None) -> Optional[str]:
    """The cooling flow mode a cooling row is scored with: 'fixed', 'variable' or None.

    Profile ``cooling_flow_mode`` fixed or variable wins and the row label is
    ignored. ``per_test`` reads the cooling row's own ``flow_config`` only:
    var / variable is variable, anything else (fixed, std, blank, other) is
    fixed — the rule heating per_test uses. Never reads the heating flow_mode.
    Empty mode (not set) gives None.
    """
    mode = str((profile or {}).get('cooling_flow_mode') or '').strip().lower()
    if mode in ('fixed', 'variable'):
        return mode
    if mode == 'per_test':
        fc = str(flow_config or '').strip().lower()
        return 'variable' if fc in VARIABLE_FLOW_LABELS else 'fixed'
    return None


def _is_air_water(profile: Optional[Dict[str, Any]]) -> bool:
    return str((profile or {}).get('unit_type') or '').strip().lower() == 'air_water'


def resolve_cooling_design(profile: Optional[Dict[str, Any]],
                           condition_set_id: Optional[str] = None,
                           flow_config: Any = None) -> Dict[str, Any]:
    """Cooling design capacity and cooling water flow from the profile's cooling keys.

    Returns {pdesignc_kw, mode, flow_type, flow_set_value}; all None unless the
    profile is air_water. The capacity does not depend on the mode. mode is
    'fixed', 'variable' or None (not set); a per_test profile gives the row's
    mode from ``flow_config`` (``cooling_row_flow_mode``). Only fixed mode
    carries a type and a value, either of which may be None. Both numbers are typed by the analyst:
    neither is derived from the other. Never reads the heating pdesign_kw /
    flow_mode / flow_type / flow_set_value or the source_flow_* keys. A cooling
    row's flow is compared with the fixed cooling flow, and its stored cooling
    capacity with the building cooling load scaled from ``pdesignc_kw``.

    For ``condition_set_id`` = ecodesign_cooling_18 (the HT column) the
    capacity is read from ``pdesignc_18_kw``, the type from
    ``cooling_flow_type_ht`` and the fixed flow from ``cooling_flow_set_18``;
    an empty one stays None and never falls back to ``pdesignc_kw`` /
    ``cooling_flow_type`` / ``cooling_flow_set_value``. Only the mode is
    shared. Any other id (or none) reads the fan-coil (LT) keys, as before.
    """
    out: Dict[str, Any] = {'pdesignc_kw': None, 'mode': None,
                           'flow_type': None, 'flow_set_value': None}
    if not _is_air_water(profile):
        return out
    use_18 = is_cooling_18_condition_set(condition_set_id)
    cap_key = 'pdesignc_18_kw' if use_18 else 'pdesignc_kw'
    flow_key = 'cooling_flow_set_18' if use_18 else 'cooling_flow_set_value'
    type_key = COOLING_FLOW_TYPE_HT_KEY if use_18 else 'cooling_flow_type'
    cap = profile.get(cap_key)
    out['pdesignc_kw'] = float(cap) if cap not in (None, '') else None
    mode = cooling_row_flow_mode(profile, flow_config)
    if mode is None:
        return out
    out['mode'] = mode
    if mode == 'fixed':
        ft = str(profile.get(type_key) or '').strip().lower()
        out['flow_type'] = ft if ft in COOLING_FLOW_TYPES else None
        fv = profile.get(flow_key)
        out['flow_set_value'] = float(fv) if fv not in (None, '') else None
    return out


# --- Flow computed from an application capacity (read time, never saved) ----
# Water: cp 4183 J/(kg·K). Mass flow only: a volume flow is never computed.
FLOW_CALC_CP_J_PER_KG_K = 4183.0
# Both cooling sets: 5 K. Heating ΔT is the condition set's delta_T_variable_flow.
COOLING_FLOW_CALC_DELTA_T_K = 5.0
# Which empty flow box may be computed from which capacity box. MT is
# flow_set_value from pdesign_kw. A source flow is never computed.
HEATING_FLOW_CALC_PAIRS = {app: (FLOW_SET_APP_KEYS[app], PDESIGN_APP_KEYS[app])
                           for app in ('LT', 'MT', 'HT')}
COOLING_FLOW_CALC_PAIRS = {'fan_coil': ('cooling_flow_set_value', 'pdesignc_kw'),
                           '18': ('cooling_flow_set_18', 'pdesignc_18_kw')}


def flow_from_capacity(capacity_kw: Any, delta_t_k: Any, flow_type: Any) -> Optional[float]:
    """capacity_kW × 1000 / (4183 × ΔT) kg/s, for flow type ``mass`` only.

    None for ``volume`` or an empty type (an empty volume box stays unscored),
    and when a number is missing or not positive.
    """
    cap = _finite_float(capacity_kw)
    dt = _finite_float(delta_t_k)
    if str(flow_type or '').strip().lower() != 'mass':
        return None
    if cap is None or dt is None or cap <= 0 or dt <= 0:
        return None
    return cap * 1000.0 / (FLOW_CALC_CP_J_PER_KG_K * dt)


def _computed_flow(profile: Optional[Dict[str, Any]], flow_key: str, cap_key: str,
                   flow_type: Any, delta_t_k: Any) -> Optional[Dict[str, Any]]:
    """The computed flow when ``flow_key`` is empty and ``cap_key`` is filled."""
    if not profile:
        return None
    if _finite_float(profile.get(flow_key)) is not None:
        return None  # a typed number always wins
    ft = str(flow_type or '').strip().lower()
    value = flow_from_capacity(profile.get(cap_key), delta_t_k, ft)
    if value is None:
        return None
    return {'flow_type': ft, 'flow_set_value': value, 'unit': 'kg/s',
            'capacity_kw': _finite_float(profile.get(cap_key)), 'capacity_key': cap_key,
            'delta_t_k': float(delta_t_k), 'flow_key': flow_key, 'computed': True}


def heating_delta_t_variable_flow(application: Optional[str],
                                  condition_set_id: Optional[str] = None) -> Optional[float]:
    """The condition set's delta_T_variable_flow for LT / MT / HT, or None."""
    app = normalize_application(application)
    cid = condition_set_id
    if cid is not None and is_cooling_condition_set(cid):
        cid = None
    block = get_condition_set(cid).get('delta_T_variable_flow') or {}
    return _finite_float(block.get(app)) if app else None


def computed_heating_flow_set(profile: Optional[Dict[str, Any]], application: Optional[str],
                              condition_set_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Heating flow for ``application`` computed from that column's capacity, or None.

    Only when the column's own flow type is mass (volume or an empty type
    computes nothing), its own flow box is empty and its own capacity box is
    filled. LT and HT read only ``flow_type_<app>``, ``flow_set_<app>`` and
    ``pdesign_<app>_kw``. MT (and a row with no application) reads only
    flow_type, flow_set_value and pdesign_kw. ΔT is the condition set's delta_T_variable_flow (LT
    5 K, MT 8 K, HT 10 K). The caller uses it only after its own other sources
    are empty. Read at query time; nothing is written to the profile.
    """
    if not profile:
        return None
    app = heating_application(application)
    flow_key, cap_key = HEATING_FLOW_CALC_PAIRS[app]
    flow = heating_app_value(profile, FLOW_SET_APP_KEYS, HEATING_SINGLE_KEYS['flow_set'], app)
    if _finite_float(flow) is not None:
        return None  # a typed number always wins
    ft = resolve_heating_flow_type(profile, app)
    cap = _finite_float(profile.get(cap_key))
    dt = heating_delta_t_variable_flow(app, condition_set_id)
    value = flow_from_capacity(cap, dt, ft)
    if value is None:
        return None
    return {'flow_type': ft, 'flow_set_value': value, 'unit': 'kg/s',
            'capacity_kw': cap, 'capacity_key': cap_key,
            'delta_t_k': float(dt), 'flow_key': flow_key, 'computed': True}


def computed_cooling_flow_set(profile: Optional[Dict[str, Any]],
                              condition_set_id: Optional[str] = None,
                              flow_config: Any = None) -> Optional[Dict[str, Any]]:
    """Cooling flow computed from the cooling capacity of the row's set, or None.

    Fan coil (LT): ``cooling_flow_set_value`` from ``pdesignc_kw`` with type
    ``cooling_flow_type``. 18 °C outlet (HT): ``cooling_flow_set_18`` from
    ``pdesignc_18_kw`` with type ``cooling_flow_type_ht`` only. Air-to-water,
    cooling flow mode fixed (or per_test with a row label treated as fixed, see
    ``cooling_row_flow_mode``) and that column's own type mass only; ΔT 5 K.
    Read at query time; nothing is written to the profile.
    """
    if not _is_air_water(profile):
        return None
    if cooling_row_flow_mode(profile, flow_config) != 'fixed':
        return None
    use_18 = is_cooling_18_condition_set(condition_set_id)
    flow_key, cap_key = COOLING_FLOW_CALC_PAIRS['18' if use_18 else 'fan_coil']
    type_key = COOLING_FLOW_TYPE_HT_KEY if use_18 else 'cooling_flow_type'
    return _computed_flow(profile, flow_key, cap_key, profile.get(type_key),
                          COOLING_FLOW_CALC_DELTA_T_K)


# --- Hybrid switch temperatures (stored, not scored) ------------------------

HYBRID_UNIT_TYPE = 'hybrid_air_water'
# point → profile key. Outdoor dry bulb (°C) where the heat pump switches on,
# and where the boiler switches off.
HYBRID_SWITCH_KEYS = {'thp_on': 't_hp_on_c', 'tfb_off': 't_fb_off_c'}
# Only these heating letters span the outlet line. E (design) and F (extra
# point) are never neighbours.
HYBRID_SWITCH_LETTERS = ('A', 'B', 'C', 'D')


def _is_hybrid(profile: Optional[Dict[str, Any]]) -> bool:
    return str((profile or {}).get('unit_type') or '').strip().lower() == HYBRID_UNIT_TYPE


def _finite_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _round1_half_away(value: float) -> float:
    """One decimal, half away from zero (46.45 → 46.5, −0.25 → −0.3)."""
    from decimal import Decimal, ROUND_HALF_UP
    return float(Decimal(repr(value)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))


def resolve_hybrid_switch(profile: Optional[Dict[str, Any]], point: str,
                          climate: Optional[str] = None,
                          application: Optional[str] = None) -> Dict[str, Any]:
    """Outdoor and water conditions at a hybrid switch temperature.

    ``point`` is ``thp_on`` (profile ``t_hp_on_c``) or ``tfb_off`` (``t_fb_off_c``).
    Returns {} unless the profile is ``hybrid_air_water`` and that temperature is
    typed. Otherwise {tdb, twb, tsup, tmean}: ``tdb`` is the typed temperature,
    ``twb`` is tdb − 1 when the profile ``wb_rule`` is ``db_minus_1k`` or empty.
    ``tsup`` / ``tmean`` are the straight line between the two of heating letters
    A–D (that climate × application slice, sorted by dry bulb) that strictly
    bracket ``tdb``, rounded to one decimal; empty outside them (no extrapolation).
    Climate / application: arguments, then profile, then the heating set default.
    Deviations scores a thp_on / tfb_off row against tdb, twb and tsup
    (app.hybrid_switch_setpoints); tmean is shown only.
    """
    key = HYBRID_SWITCH_KEYS.get(str(point or '').strip().lower())
    if key is None or not _is_hybrid(profile):
        return {}
    tdb = _finite_float(profile.get(key))
    if tdb is None:
        return {}
    rule = str(profile.get('wb_rule') or '').strip().lower()
    out: Dict[str, Any] = {
        'tdb': tdb,
        'twb': (tdb - 1.0) if rule in ('', 'db_minus_1k') else None,
        'tsup': None,
        'tmean': None,
    }
    heating_id = get_default_condition_set_id()
    clim, app = resolve_climate_application(climate, application, profile, heating_id)
    cmap = get_condition_map(heating_id, climate=clim, application=app)
    points = []
    for letter in HYBRID_SWITCH_LETTERS:
        vals = cmap.get(letter)
        if not isinstance(vals, dict):
            continue
        x = _finite_float(vals.get('tdb_set'))
        if x is not None:
            points.append((x, _finite_float(vals.get('tsup_set')),
                           _finite_float(vals.get('tmean_set'))))
    points.sort(key=lambda p: p[0])
    for lo, hi in zip(points, points[1:]):
        if lo[0] < tdb < hi[0]:
            frac = (tdb - lo[0]) / (hi[0] - lo[0])
            if lo[1] is not None and hi[1] is not None:
                out['tsup'] = _round1_half_away(lo[1] + frac * (hi[1] - lo[1]))
            if lo[2] is not None and hi[2] is not None:
                out['tmean'] = _round1_half_away(lo[2] + frac * (hi[2] - lo[2]))
            break
    return out


# --- EN 14511-3:2022 pump arrangement (pump correction) ---------------------

PUMP_ARRANGEMENTS = ('integrated', 'not_supplied')
PUMP_TYPES = ('glandless', 'dry_motor')
# Indoor pump keys (every unit type) and source pump keys (water-to-water only).
INDOOR_PUMP_KEYS = ('pump_arrangement', 'pump_type', 'pump_ie')
SOURCE_PUMP_KEYS = ('source_pump_arrangement', 'source_pump_type', 'source_pump_ie')
PUMP_PROFILE_KEYS = INDOOR_PUMP_KEYS + SOURCE_PUMP_KEYS


def normalize_pump_type(value: Any) -> str:
    """'' for empty; 'dry_motor' also for 'dry-motor' / 'dry motor'."""
    return str(value or '').strip().lower().replace('-', '_').replace(' ', '_')


def pump_ie_value(value: Any) -> Optional[float]:
    """Motor efficiency IE as a fraction 0 < IE <= 1; None when empty or unusable."""
    if value in (None, ''):
        return None
    try:
        ie = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(ie) or ie <= 0 or ie > 1:
        return None
    return ie


def resolve_pump(profile: Optional[Dict[str, Any]], side: str = 'indoor') -> Dict[str, Any]:
    """Pump arrangement for the EN 14511-3 pump correction.

    Returns {arrangement, pump_type, ie}; all None when unset. ``side`` is
    'indoor' (pump_* keys, every unit type) or 'source' (source_pump_* keys,
    water_water only). arrangement is 'integrated' or 'not_supplied'. Only an
    integrated pump carries a type: empty counts as glandless. ``ie`` is read
    only for an integrated dry-motor pump and stays None when empty or outside
    0 < IE <= 1; it is never defaulted (0.88 is the not-supplied value, applied
    by the correction itself).
    """
    out: Dict[str, Any] = {'arrangement': None, 'pump_type': None, 'ie': None}
    prefix = 'source_' if side == 'source' else ''
    if not profile or (side == 'source' and not _is_water_water(profile)):
        return out
    arrangement = str(profile.get(prefix + 'pump_arrangement') or '').strip().lower()
    if arrangement not in PUMP_ARRANGEMENTS:
        return out
    out['arrangement'] = arrangement
    if arrangement == 'integrated':
        ptype = normalize_pump_type(profile.get(prefix + 'pump_type'))
        out['pump_type'] = 'dry_motor' if ptype == 'dry_motor' else 'glandless'
        if out['pump_type'] == 'dry_motor':
            out['ie'] = pump_ie_value(profile.get(prefix + 'pump_ie'))
    return out


# --- Unit types / checks ----------------------------------------------------

def load_unit_types() -> Dict[str, Any]:
    global _unit_types_cache
    if _unit_types_cache is None:
        _unit_types_cache = _read_json(os.path.join(_CONFIG_DIR, 'unit_types.json'), default={}) or {}
    return _unit_types_cache


def load_checks() -> Dict[str, Any]:
    global _checks_cache
    if _checks_cache is None:
        _checks_cache = _read_json(os.path.join(_CONFIG_DIR, 'checks.json'), default={}) or {}
    return _checks_cache


# --- Profiles ---------------------------------------------------------------

def _profile_dirs() -> List[Tuple[str, str]]:
    """Return (source_label, directory) pairs in load order (later overrides earlier)."""
    return [
        ('examples', os.path.join(_CONFIG_DIR, 'profiles', 'examples')),
        ('shared', os.path.join(_CONFIG_DIR, 'profiles', 'shared')),
        ('local', os.path.join(_CONFIG_DIR, 'profiles', 'local')),
    ]


def _profiles_on_disk_fingerprint() -> Tuple[Tuple[str, float], ...]:
    """Detect added/renamed/edited JSON files without restarting Flask."""
    parts: List[Tuple[str, float]] = []
    for _, directory in _profile_dirs():
        if not os.path.isdir(directory):
            continue
        try:
            names = os.listdir(directory)
        except OSError:
            continue
        for name in names:
            if not name.lower().endswith('.json'):
                continue
            path = os.path.join(directory, name)
            try:
                parts.append((path, os.path.getmtime(path)))
            except OSError:
                continue
    return tuple(sorted(parts))


def load_all_profiles() -> Dict[str, Dict[str, Any]]:
    """profile_id -> profile dict (local overrides shared/examples)."""
    global _profiles_cache, _profiles_cache_fingerprint
    fingerprint = _profiles_on_disk_fingerprint()
    if _profiles_cache is not None and _profiles_cache_fingerprint == fingerprint:
        return _profiles_cache
    profiles: Dict[str, Dict[str, Any]] = {}
    for source, directory in _profile_dirs():
        if not os.path.isdir(directory):
            continue
        for name in sorted(os.listdir(directory)):
            if not name.lower().endswith('.json'):
                continue
            path = os.path.join(directory, name)
            try:
                data = _read_json(path, default=None)
            except Exception as exc:
                warnings.warn(f'Could not load profile {path}: {exc}')
                continue
            if not isinstance(data, dict):
                continue
            pid = data.get('profile_id') or os.path.splitext(name)[0]
            data = deepcopy(data)
            data['profile_id'] = pid
            data['_source'] = source
            data['_path'] = path
            profiles[pid] = data
    _profiles_cache = profiles
    _profiles_cache_fingerprint = fingerprint
    return profiles


def list_profiles() -> List[Dict[str, Any]]:
    return sorted(load_all_profiles().values(), key=lambda p: p.get('profile_id') or '')


def get_profile(profile_id: Optional[str]) -> Optional[Dict[str, Any]]:
    if not profile_id:
        return None
    return load_all_profiles().get(str(profile_id))


def profile_json_path(profile_id: str, destination: str = 'local') -> str:
    dest_map = {
        'local': os.path.join(_CONFIG_DIR, 'profiles', 'local'),
        'shared': os.path.join(_CONFIG_DIR, 'profiles', 'shared'),
        'examples': os.path.join(_CONFIG_DIR, 'profiles', 'examples'),
    }
    dest = destination if destination in dest_map else 'local'
    return os.path.join(dest_map[dest], f'{profile_id}.json')


def save_profile(profile: Dict[str, Any], destination: str = 'local',
                 clear_keys: Tuple[str, ...] = ()) -> str:
    """Write a profile JSON. destination: local | shared | examples.

    ``clear_keys`` are removed from the stored file (a field left empty is not
    written at all, rather than stored as null).
    """
    pid = profile.get('profile_id')
    if not pid:
        raise ValueError('profile_id is required')
    path = profile_json_path(str(pid), destination)
    to_save = {
        k: v for k, v in profile.items()
        if not str(k).startswith('_')
        and k not in (
            'destination', 'original_profile_id', 'original_destination',
            'update_entries', 'entry_count',
        )
    }
    existing: Dict[str, Any] = {}
    if os.path.isfile(path):
        loaded = _read_json(path, default={})
        if isinstance(loaded, dict):
            existing = loaded
    for key in tuple(clear_keys or ()) + RETIRED_PROFILE_KEYS:
        existing.pop(key, None)
        to_save.pop(key, None)
    existing.update(to_save)
    _write_json(path, existing)
    reload_all()
    return path


def delete_profile(profile_id: str, destination: str = 'local') -> bool:
    path = profile_json_path(profile_id, destination)
    if os.path.isfile(path):
        os.remove(path)
        reload_all()
        return True
    return False


def _pattern_match(filename: str, pattern: str) -> bool:
    base = os.path.basename(filename or '')
    return fnmatch.fnmatch(base, pattern)


def resolve_profile(file_name: Optional[str] = None,
                    hp_id: Any = None,
                    profile_id: Optional[str] = None) -> Tuple[Optional[Dict[str, Any]], str]:
    """Resolve a unit profile.

    Returns (profile_or_None, reason) where reason is how it was resolved.
    """
    profiles = load_all_profiles()
    if profile_id:
        p = profiles.get(str(profile_id))
        if p:
            return p, 'explicit_profile_id'
        return None, f'explicit_profile_id_missing:{profile_id}'

    base = os.path.basename(file_name or '')
    # Prefer longest / most specific pattern match
    matches: List[Tuple[int, Dict[str, Any]]] = []
    for p in profiles.values():
        for pat in p.get('filename_patterns') or []:
            if fnmatch.fnmatch(base, pat):
                matches.append((len(str(pat)), p))
                break
    if matches:
        matches.sort(key=lambda t: t[0], reverse=True)
        return matches[0][1], 'filename_pattern'

    if hp_id is not None and str(hp_id).strip() != '':
        key = str(hp_id).strip()
        key_norm = key.lower()
        for p in profiles.values():
            aliases = [str(a).strip().lower() for a in (p.get('hp_id_aliases') or [])]
            if key_norm in aliases:
                return p, 'hp_id_alias'
            # Also match trailing digits of profile_id e.g. BAM_HP1 → 1
            pid = str(p.get('profile_id') or '')
            if pid.upper().endswith('HP' + key.upper()) or pid.upper().endswith('_' + key.upper()):
                return p, 'hp_id_suffix'

    return None, 'unresolved'


def resolve_buh_cap(file_name: Optional[str],
                    hp_id: Any = None,
                    profile_id: Optional[str] = None,
                    fallback_cap_values: Optional[Dict[str, float]] = None,
                    default_cap: Optional[float] = None) -> Tuple[Optional[float], str]:
    """Return (cap_kw, status). status: profile | legacy_prefix | default_warned | missing."""
    profile, reason = resolve_profile(file_name=file_name, hp_id=hp_id, profile_id=profile_id)
    if profile is not None and profile.get('buh_power_cap_kw') is not None:
        return float(profile['buh_power_cap_kw']), f'profile:{profile.get("profile_id")}:{reason}'

    # Legacy filename-prefix map (migration fallback)
    if fallback_cap_values and file_name:
        for prefix, value in fallback_cap_values.items():
            if str(file_name).startswith(prefix):
                msg = (f'BUH cap for {file_name} taken from legacy cap_values[{prefix!r}] '
                       f'(no profile buh_power_cap_kw); migrate to a unit profile.')
                print(f'WARNING: {msg}')
                warnings.warn(msg)
                return float(value), f'legacy_prefix:{prefix}'

    if default_cap is not None:
        msg = (f'No BUH power cap configured for file={file_name!r} hp_id={hp_id!r}; '
               f'using default_cap={default_cap}. Configure a unit profile to silence this.')
        print(f'WARNING: {msg}')
        warnings.warn(msg)
        return float(default_cap), 'default_warned'

    msg = f'No BUH power cap configured for file={file_name!r} hp_id={hp_id!r}'
    print(f'WARNING: {msg}')
    warnings.warn(msg)
    return None, 'missing'


DP_SET_KEY = 'dp_set_bar'
DP_COOLING_SET_KEY = 'dp_cooling_set_bar'
DP_SOURCE_SET_KEY = 'dp_source_set_bar'
# Profile keys that are no longer part of a profile. Saving removes them from the
# stored JSON; nothing reads or converts their value.
RETIRED_PROFILE_KEYS = ('dp_set_pa',)


def resolve_dp_set_bar(profile: Optional[Dict[str, Any]],
                       key: str = DP_SET_KEY) -> Optional[float]:
    """Pressure-difference set in bar, or None when the profile has none.

    ``dp_set_bar`` is the heating / hybrid sink set, ``dp_cooling_set_bar`` the
    cooling sink set and ``dp_source_set_bar`` the water-to-water source set
    (pass the key). All are bar, the unit of the stored sheet columns
    ``Pressure difference`` and ``Pressure difference_source`` (import writes
    kPa × 0.01). The number is used as typed: nothing is scaled. This is not
    ``dpfix`` on a results row: that column is a yes/no flag and is never read
    here.
    """
    if not profile:
        return None
    raw = profile.get(key)
    if raw in (None, ''):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return value


def resolve_heating_dp_set_bar(profile: Optional[Dict[str, Any]],
                               application: Optional[str]) -> Optional[float]:
    """Heating sink pressure set in bar for the row's application, or None.

    LT / HT: only ``dp_set_<app>_bar``; empty means no pressure check. MT and
    no application: only ``dp_set_bar``. Read the same way as
    ``resolve_dp_set_bar`` (positive bar, used as typed).
    """
    if not profile:
        return None
    app = heating_application(application)
    return resolve_dp_set_bar(profile, DP_SET_APP_KEYS[app])


def resolve_source_dp_set_bar(profile: Optional[Dict[str, Any]],
                              application: Optional[str]) -> Optional[float]:
    """Water-to-water source pressure set in bar for the row's application, or None.

    LT / HT: only ``dp_source_<app>_bar``; empty means no source pressure check
    (never ``dp_source_set_bar``). MT and no application: only
    ``dp_source_set_bar`` (never the retired ``dp_source_mt_bar``).
    """
    if not profile:
        return None
    app = heating_application(application)
    return resolve_dp_set_bar(profile, DP_SOURCE_APP_KEYS[app])


# Reason prefix for an LT / HT row whose own box is empty: the caller must not
# fall back to hp_design.
PROFILE_APP_EMPTY = 'profile_app_empty'


def resolve_flow_set(file_name: Optional[str] = None,
                     hp_id: Any = None,
                     profile_id: Optional[str] = None,
                     application: Optional[str] = None) -> Tuple[Optional[str], Optional[float], str]:
    """Return (flow_type, flow_set_value, reason).

    ``application`` is the row's LT / MT / HT. Each application has its own
    ``flow_type_<app>`` and ``flow_set_<app>``. LT / HT read only those; an
    empty one gives no flow and the reason ``profile_app_empty`` (the caller
    must not use hp_design). MT and no application read only ``flow_type`` /
    ``flow_set_value``. Nothing is derived from capacity here:
    see ``computed_heating_flow_set``.
    """
    profile, reason = resolve_profile(file_name=file_name, hp_id=hp_id, profile_id=profile_id)
    if profile is None:
        return None, None, reason
    ft = resolve_heating_flow_type(profile, application)
    fv = heating_app_value(profile, FLOW_SET_APP_KEYS, HEATING_SINGLE_KEYS['flow_set'], application)
    if ft and fv is not None:
        return ft, float(fv), f'profile:{profile.get("profile_id")}:{reason}'
    if heating_app_own_only(profile, application):
        return None, None, f'{PROFILE_APP_EMPTY}:{profile.get("profile_id")}'
    return None, None, f'profile_incomplete:{profile.get("profile_id")}'


def resolve_pdesign(file_name: Optional[str] = None,
                    hp_id: Any = None,
                    profile_id: Optional[str] = None,
                    application: Optional[str] = None) -> Tuple[Optional[float], str]:
    """Return (pdesign_kw, reason).

    ``application`` is the row's LT / MT / HT. LT / HT read only
    ``pdesign_<app>_kw``; an empty one gives None with the reason
    ``profile_app_empty`` (the caller must not use hp_design). MT and no
    application read only ``pdesign_kw``.
    """
    profile, reason = resolve_profile(file_name=file_name, hp_id=hp_id, profile_id=profile_id)
    if profile is None:
        return None, reason
    typed = heating_app_value(profile, PDESIGN_APP_KEYS, HEATING_SINGLE_KEYS['pdesign'], application)
    if typed is not None:
        return float(typed), f'profile:{profile.get("profile_id")}:{reason}'
    if heating_app_own_only(profile, application):
        return None, f'{PROFILE_APP_EMPTY}:{profile.get("profile_id")}'
    return None, f'profile_incomplete:{profile.get("profile_id")}'


def hp_id_from_profile(profile_id: Optional[str]) -> Optional[int]:
    """Derive hp_id from a profile's first numeric alias, or from the trailing
    digit of its profile_id (e.g. BAM_HP3 → 3, HPT_RRT1 → 1)."""
    if not profile_id:
        return None
    p = get_profile(profile_id)
    if not p:
        return None
    for alias in p.get('hp_id_aliases') or []:
        s = str(alias).strip()
        m = re.match(r'^(\d+)\s*[A-Za-z]?$', s)
        if m:
            return int(m.group(1))
    pid = str(p.get('profile_id') or '')
    m = re.search(r'(\d+)$', pid)
    if m:
        return int(m.group(1))
    return None


def suggest_profile_id_from_hp(hp_id: Any) -> Optional[str]:
    """Map legacy hp_id 1/2/3/9 → BAM_HPn when such a profile exists."""
    if hp_id is None:
        return None
    s = str(hp_id).strip()
    m = __import__('re').match(r'^(\d+)', s)
    if not m:
        return None
    candidate = f'BAM_HP{m.group(1)}'
    if candidate in load_all_profiles():
        return candidate
    p, _ = resolve_profile(hp_id=hp_id)
    return p.get('profile_id') if p else None


def normalize_hp_id(value: Any) -> str:
    """Collapse sub-unit hp ids onto their base heat pump number.

    e.g. '1a' -> '1', '1b' -> '1', '1' -> '1'. Whitespace-only values become ''.
    """
    s = '' if value is None else str(value).strip()
    if not s or s.lower() in ('none', 'nan'):
        return ''
    m = re.match(r'^(\d+)\s*[A-Za-z]?$', s)
    return m.group(1) if m else s


def _nonempty_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            if float(value) == int(value):
                s = str(int(value))
            else:
                s = str(value)
        except (ValueError, TypeError, OverflowError):
            s = str(value)
    else:
        s = str(value).strip()
    if not s or s.lower() in ('none', 'nan'):
        return None
    return s


def _first_nonempty(entry: Dict[str, Any], keys: List[str]) -> Optional[str]:
    for key in keys:
        if key not in entry:
            continue
        s = _nonempty_str(entry.get(key))
        if s is not None:
            return s
    return None


def entry_hp_id(entry: Optional[Dict[str, Any]]) -> Optional[str]:
    """Read HP_ID / hp_id from a results row; whitespace counts as missing."""
    raw = _first_nonempty(entry or {}, ['HP_ID', 'hp_id', 'hpid', 'Hp Id'])
    if raw is None:
        return None
    return normalize_hp_id(raw) or None


def entry_flow_config(entry: Optional[Dict[str, Any]]) -> Optional[str]:
    raw = _first_nonempty(
        entry or {},
        ['flow_config', 'Flow_Config', 'Flow config', 'Flow_config'],
    )
    return raw.lower() if raw else None


def entry_profile_id(entry: Optional[Dict[str, Any]]) -> Optional[str]:
    return _first_nonempty(entry or {}, ['profile_id'])


def _compact_unit_label(profile: Optional[Dict[str, Any]], hp_id: Optional[str], fallback: str) -> str:
    """BAM: HP{n} when hp_id is present. Otherwise a short profile name, not a long display_name."""
    if hp_id:
        return f'HP{hp_id}'
    if profile:
        name = str(profile.get('display_name') or '').strip()
        pid = str(profile.get('profile_id') or '').strip()
        if name and len(name) <= 32:
            return name
        if pid:
            return pid
        if name:
            return name
    return fallback


def unit_key_and_label(entry: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Stable grouping identity for scatter / dTreturn / period statistics.

    unit_key:
      stored profile_id
      else resolve_profile(file_name, hp_id).profile_id
      else HP{normalized hp_id}
      else file_name
      else 'unresolved'

    label: HP{n} when hp_id is present (BAM); otherwise a compact profile name
    or the file name so unresolved HPT files are not merged.
    """
    entry = entry or {}
    stored_pid = entry_profile_id(entry)
    hp = entry_hp_id(entry)
    fname = _nonempty_str(entry.get('file_name'))
    flow = entry_flow_config(entry) or ''

    profile: Optional[Dict[str, Any]] = None
    source = 'unresolved'
    key = 'unresolved'

    if stored_pid:
        profile = get_profile(stored_pid)
        key = stored_pid
        source = 'explicit_profile_id'
    else:
        profile, reason = resolve_profile(file_name=fname, hp_id=hp, profile_id=None)
        if profile and profile.get('profile_id'):
            key = str(profile.get('profile_id'))
            source = reason
        elif hp:
            key = f'HP{hp}'
            source = 'hp_id_fallback'
        elif fname:
            key = fname
            source = 'file_name'
        else:
            key = 'unresolved'
            source = 'unresolved'

    label = _compact_unit_label(profile, hp, key)
    return {
        'unit_key': key,
        'label': label,
        'source': source,
        'hp_id': hp or '',
        'flow_config': flow,
        'profile_id': stored_pid or ((profile or {}).get('profile_id') or '') or '',
        'file_name': fname or '',
        'unresolved': '1' if source in ('file_name', 'unresolved') else '',
    }


def format_unit_flow_label(label: str, flow_config: Optional[str] = None) -> str:
    flow = (flow_config or '').strip()
    if flow:
        return f'{label} ({flow})'
    return label


def disambiguate_labels(idents: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """When the same hp_id maps to multiple profile_ids, switch labels to
    profile names so users can tell BAM_HP1 apart from HPT_RRT1."""
    hp_to_profiles: Dict[str, set] = {}
    for ident in idents:
        hp = ident.get('hp_id') or ''
        pid = ident.get('profile_id') or ''
        if hp and pid:
            hp_to_profiles.setdefault(hp, set()).add(pid)
    ambiguous_hps = {hp for hp, pids in hp_to_profiles.items() if len(pids) > 1}
    if not ambiguous_hps:
        return idents
    out = []
    for ident in idents:
        ident = dict(ident)
        if ident.get('hp_id') in ambiguous_hps and ident.get('profile_id'):
            profile = get_profile(ident['profile_id'])
            ident['label'] = _compact_unit_label(profile, None, ident['unit_key'])
        out.append(ident)
    return out


def list_units_from_entries(entries: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Unique units in display order (label, then unit_key)."""
    seen: Dict[str, Dict[str, str]] = {}
    for entry in entries:
        ident = unit_key_and_label(entry)
        seen.setdefault(ident['unit_key'], ident)
    raw = list(seen.values())
    raw = disambiguate_labels(raw)
    return sorted(raw, key=lambda u: (str(u.get('label') or '').lower(), u['unit_key']))
