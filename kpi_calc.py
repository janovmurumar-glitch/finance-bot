import math
import re
from typing import Any, Dict, Optional, Tuple

HOURLY_RATE = 28_017
FP_COEFF = 0.5
FP_RATE = HOURLY_RATE * FP_COEFF       # 14 008.5 сум/час (50% от ставки)
TAX_RATE = 0.12
COMPLIANCE_BONUS_RATE = 0.10           # +10% от суммы премии за KPI 1–3
SHIFT_HOURS = 8.0                      # стандартная смена (8 ч)

# Точная шкала по расчётнику: допустимое / целевое / максимальное / агрессивное
PAYOUT_SCALE = (60.0, 100.0, 150.0, 200.0)

THRESHOLDS: Dict[str, Dict[str, Any]] = {
    "specialist": {
        "aht":  {"weight": 0.30, "levels": (550, 455, 290, 270), "lower_is_better": True},
        "csi":  {"weight": 0.30, "levels": (3.80, 3.90, 4.20, 4.30), "lower_is_better": False},
        "grad": {"weight": 0.40, "levels": (145.0, 147.0, 149.0, 150.0), "lower_is_better": False},
    },
    "senior": {
        "aht":  {"weight": 0.30, "levels": (360, 310, 260, 210), "lower_is_better": True},
        "csi":  {"weight": 0.30, "levels": (4.10, 4.20, 4.50, 4.60), "lower_is_better": False},
        "grad": {"weight": 0.40, "levels": (147.0, 148.0, 149.0, 150.0), "lower_is_better": False},
    },
}


def build_default_kpi_config(kpi_role: str = "specialist") -> dict:
    role_key = kpi_role if kpi_role in THRESHOLDS else "specialist"
    t = THRESHOLDS[role_key]
    return {
        "kpi_role": role_key,
        "hourly_rate": float(HOURLY_RATE),
        "fp_coeff": float(FP_COEFF),
        "tax_rate": float(TAX_RATE),
        "compliance_bonus_rate": float(COMPLIANCE_BONUS_RATE),
        "shift_hours": float(SHIFT_HOURS),
        "payout_scale": tuple(float(x) for x in PAYOUT_SCALE),
        "aht": {
            "weight": float(t["aht"]["weight"]),
            "levels": tuple(float(x) for x in t["aht"]["levels"]),
            "lower_is_better": True,
        },
        "csi": {
            "weight": float(t["csi"]["weight"]),
            "levels": tuple(float(x) for x in t["csi"]["levels"]),
            "lower_is_better": False,
        },
        "grad": {
            "weight": float(t["grad"]["weight"]),
            "levels": tuple(float(x) for x in t["grad"]["levels"]),
            "lower_is_better": False,
        },
    }


def parse_float_input(raw_text: Optional[str]) -> float:
    """Поддерживает точку и запятую ('4,15' / '4.15'), знак '%', отсекает NaN и бесконечность."""
    cleaned = (raw_text or "").strip().replace("%", "").replace(" ", "").replace(",", ".")
    if not cleaned:
        raise ValueError("Пустое значение.")
    value = float(cleaned)
    if not math.isfinite(value):
        raise ValueError("Введите корректное число.")
    return value


def parse_aht_to_sec(aht_str: Optional[str]) -> int:
    """
    Разбирает AHT в формате:
    - ММ:СС (например '04:50' или '4:50')
    - Ч:ММ:СС (например '0:04:50')
    - секунды целым числом >= 60 (например '290')
    """
    raw = (aht_str or "").strip()
    if not raw:
        raise ValueError("Введите AHT в формате ММ:СС (например: 04:50).")

    if ":" not in raw:
        if not re.fullmatch(r"\d+", raw):
            raise ValueError("Формат AHT должен быть ММ:СС (например: 04:50) или в секундах (например: 290).")
        secs = int(raw)
        if secs < 60 or secs > 7200:
            raise ValueError(
                "Если вводите без двоеточия — укажите секунды (от 60 до 7200), "
                "либо формат ММ:СС (например: 04:50)."
            )
        return secs

    parts_raw = raw.split(":")
    if len(parts_raw) not in (2, 3) or not all(p.isdigit() for p in parts_raw):
        raise ValueError("Формат AHT должен быть ММ:СС или Ч:ММ:СС (например: 04:50 или 0:04:50).")

    parts = [int(p) for p in parts_raw]
    if len(parts) == 2:
        mins, secs = parts
        if mins < 0 or secs < 0 or secs >= 60:
            raise ValueError("Секунды в ММ:СС должны быть от 00 до 59 (например: 04:50).")
        total = mins * 60 + secs
    else:
        hrs, mins, secs = parts
        if hrs < 0 or mins < 0 or mins >= 60 or secs < 0 or secs >= 60:
            raise ValueError("В Ч:ММ:СС минуты и секунды должны быть от 00 до 59 (например: 0:04:50).")
        total = hrs * 3600 + mins * 60 + secs

    if total <= 0 or total > 7200:
        raise ValueError("AHT должен быть больше 00:00 и не выше 2:00:00.")
    return total


def format_sec_to_aht(seconds: int) -> str:
    sec = max(0, int(seconds))
    hrs, rem = divmod(sec, 3600)
    mins, s = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}:{mins:02d}:{s:02d}"
    return f"{mins:02d}:{s:02d}"


def calc_kpi_pct(value: float, levels: tuple, scale: tuple, lower_is_better: bool) -> float:
    if lower_is_better:
        if value > levels[0]:
            return 0.0
        if value <= levels[-1]:
            return float(scale[-1])
        for i in range(len(levels) - 1):
            hi, lo = levels[i], levels[i + 1]
            if lo <= value <= hi:
                if hi == lo:
                    return float(scale[i + 1])
                pos = (hi - value) / (hi - lo)
                return float(scale[i] + pos * (scale[i + 1] - scale[i]))
    else:
        if value < levels[0]:
            return 0.0
        if value >= levels[-1]:
            return float(scale[-1])
        for i in range(len(levels) - 1):
            lo, hi = levels[i], levels[i + 1]
            if lo <= value <= hi:
                if hi == lo:
                    return float(scale[i + 1])
                pos = (value - lo) / (hi - lo)
                return float(scale[i] + pos * (scale[i + 1] - scale[i]))
    return 0.0



def get_adherence_coeff(adherence: float) -> Tuple[float, str]:
    """
    Коэффициент по таблице Adherence (Соответствие):
    - >= 95%       -> x1.1 (Премия повышается на 10%)
    - 90 - 94.9%   -> x1.0 (Без изменений)
    - 85 - 89.9%   -> x0.9 (Премия снижается на 10%)
    - < 85%        -> x0.8 (Премия снижается на 20%)
    """
    val = float(adherence)
    if val >= 95.0:
        return 1.1, "премия +10%"
    if val >= 90.0:
        return 1.0, "без изменений"
    if val >= 85.0:
        return 0.9, "премия −10%"
    return 0.8, "премия −20%"


def calculate_bonus_exact(
    hours: float,
    aht: str,
    csi: float,
    grad: float,
    role: str = "specialist",
    has_compliance_bonus: bool = True,
    adherence: Optional[float] = None,
    multi_bonus: float = 0.0,
    extra_bonus: float = 0.0,
    fp_rate: Optional[float] = None,
    kpi_config: Optional[dict] = None,
) -> dict:
    cfg = kpi_config or build_default_kpi_config(role)
    aht_sec = parse_aht_to_sec(aht)

    hourly_rate = float(cfg.get("hourly_rate", HOURLY_RATE))
    fp_coeff = float(cfg.get("fp_coeff", FP_COEFF))
    actual_fp_rate = float(fp_rate) if fp_rate is not None else hourly_rate * fp_coeff
    tax_rate = float(cfg.get("tax_rate", TAX_RATE))
    compliance_rate = float(cfg.get("compliance_bonus_rate", COMPLIANCE_BONUS_RATE))
    scale = tuple(float(x) for x in cfg.get("payout_scale", PAYOUT_SCALE))

    fp_total = float(hours) * actual_fp_rate
    fp_1 = fp_total * float(cfg["aht"]["weight"])
    fp_2 = fp_total * float(cfg["csi"]["weight"])
    fp_3 = fp_total * float(cfg["grad"]["weight"])

    p1 = calc_kpi_pct(aht_sec, tuple(cfg["aht"]["levels"]), scale, True)
    p2 = calc_kpi_pct(float(csi), tuple(cfg["csi"]["levels"]), scale, False)
    p3 = calc_kpi_pct(float(grad), tuple(cfg["grad"]["levels"]), scale, False)

    bonus_1 = fp_1 * (p1 / 100.0)
    bonus_2 = fp_2 * (p2 / 100.0)
    bonus_3 = fp_3 * (p3 / 100.0)

    kpi_bonus_total = bonus_1 + bonus_2 + bonus_3
    kpi_pct_total = (kpi_bonus_total / fp_total * 100.0) if fp_total else 0.0

    if adherence is not None:
        adh_val = float(adherence)
        adherence_coeff, adherence_note = get_adherence_coeff(adh_val)
        if has_compliance_bonus:
            effective_coeff = adherence_coeff
            compliance_bonus = kpi_bonus_total * (effective_coeff - 1.0)
        else:
            effective_coeff = 1.0
            compliance_bonus = 0.0
    else:
        adh_val = None
        adherence_coeff = (1.0 + compliance_rate) if has_compliance_bonus else 1.0
        adherence_note = f"комплаенс +{round(compliance_rate * 100)}%" if has_compliance_bonus else "выкл"
        effective_coeff = adherence_coeff
        compliance_bonus = kpi_bonus_total * compliance_rate if has_compliance_bonus else 0.0

    bonus_gross = (kpi_bonus_total * effective_coeff) + float(multi_bonus) + float(extra_bonus)
    bonus_pct_final = (bonus_gross / fp_total * 100.0) if fp_total else 0.0
    bonus_net = bonus_gross * (1.0 - tax_rate)

    return {
        "kpi_role": cfg.get("kpi_role", role),
        "hours": round(float(hours), 2),
        "hourly_rate": round(hourly_rate, 2),
        "fp_rate": round(actual_fp_rate, 2),
        "tax_rate": tax_rate,
        "compliance_rate": compliance_rate,
        "aht_sec": aht_sec,
        "aht_formatted": format_sec_to_aht(aht_sec),
        "fp_total": round(fp_total, 2),
        "p_kpi1": round(p1, 1),
        "p_kpi2": round(p2, 1),
        "p_kpi3": round(p3, 1),
        "bonus_kpi1": round(bonus_1),
        "bonus_kpi2": round(bonus_2),
        "bonus_kpi3": round(bonus_3),
        "kpi_bonus_total": round(kpi_bonus_total),
        "kpi_pct_total": round(kpi_pct_total, 1),
        "adherence": round(adh_val, 2) if adh_val is not None else None,
        "adherence_coeff": round(effective_coeff, 2),
        "adherence_note": adherence_note,
        "compliance_bonus": round(compliance_bonus, 2),
        "bonus_gross": round(bonus_gross),
        "bonus_pct_final": round(bonus_pct_final, 1),
        "bonus_net": round(bonus_net),
    }
